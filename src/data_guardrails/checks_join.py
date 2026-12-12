"""Check de cardinalidade de join (detecção de fan-out)."""
from __future__ import annotations

from typing import Sequence

import duckdb

from ._sql import Source, as_list, connect, qident, relation
from .result import CheckResult, Status

EXPECTED = {
    # expected -> (esquerda precisa ser única?, direita precisa ser única?)
    "one_to_one": (True, True),
    "one_to_many": (True, False),
    "many_to_one": (False, True),
    "many_to_many": (False, False),
}


def _key_stats(con, rel: str, keys: list[str], sample: int) -> dict:
    cols = ", ".join(qident(k) for k in keys)
    not_null = " AND ".join(f"{qident(k)} IS NOT NULL" for k in keys)
    grouped = f"SELECT {cols}, COUNT(*) AS __n FROM {rel} WHERE {not_null} GROUP BY {cols}"
    n_keys, dup_keys, dup_rows, max_mult = con.execute(
        f"""SELECT COUNT(*), COUNT(*) FILTER (WHERE __n > 1),
                   COALESCE(SUM(__n) FILTER (WHERE __n > 1), 0), COALESCE(MAX(__n), 0)
            FROM ({grouped})"""
    ).fetchone()
    rows, null_keys = con.execute(
        f"SELECT COUNT(*), COUNT(*) FILTER (WHERE NOT ({not_null})) FROM {rel}"
    ).fetchone()
    examples = []
    if dup_keys:
        df = con.execute(f"{grouped} HAVING COUNT(*) > 1 ORDER BY __n DESC, {cols} LIMIT {int(sample)}").df()
        examples = [
            {**{k: (v.item() if hasattr(v, "item") else v) for k, v in row.items() if k != "__n"},
             "rows": int(row["__n"])}
            for row in df.to_dict("records")
        ]
    return {
        "rows": int(rows), "distinct_keys": int(n_keys), "null_keys": int(null_keys),
        "duplicated_keys": int(dup_keys), "rows_in_duplicated_keys": int(dup_rows),
        "max_rows_per_key": int(max_mult), "examples": examples,
    }


def check_join(
    left: Source,
    right: Source,
    on: str | Sequence[str],
    expected: str = "many_to_one",
    *,
    con: duckdb.DuckDBPyConnection | None = None,
    max_unmatched_ratio: float | None = None,
    max_fan_out: float | None = None,
    sample: int = 5,
    name: str | None = None,
    severity: str = "error",
) -> CheckResult:
    """Verifica se um join respeita a cardinalidade esperada.

    `left`/`right` podem ser DataFrames pandas, nomes de tabela ou queries SQL.
    Falha se o lado "um" tiver chave repetida (o join multiplicaria linhas),
    se a razão linhas_pós_left_join / linhas_left passar de `max_fan_out`, ou se
    a fração de linhas da esquerda sem par passar de `max_unmatched_ratio`.
    """
    if expected not in EXPECTED:
        raise ValueError(f"expected deve ser um de {sorted(EXPECTED)}, recebido {expected!r}")
    keys = as_list(on)
    con = connect(con)
    lrel, rrel = relation(con, left), relation(con, right)
    name = name or f"join[{expected}] on {', '.join(keys)}"

    lstats = _key_stats(con, lrel, keys, sample)
    rstats = _key_stats(con, rrel, keys, sample)
    cond = " AND ".join(f"l.{qident(k)} = r.{qident(k)}" for k in keys)
    joined_rows, unmatched = con.execute(
        f"""SELECT COUNT(*), COUNT(*) FILTER (WHERE r.__dg_match IS NULL)
            FROM {lrel} l LEFT JOIN (SELECT *, 1 AS __dg_match FROM {rrel}) r ON {cond}"""
    ).fetchone()
    left_rows = lstats["rows"]
    fan_out = joined_rows / left_rows if left_rows else 1.0
    unmatched_ratio = unmatched / left_rows if left_rows else 0.0

    problems = []
    need_left_unique, need_right_unique = EXPECTED[expected]
    if need_right_unique and rstats["duplicated_keys"]:
        problems.append(
            f"lado direito deveria ser único, mas {rstats['duplicated_keys']:,} chave(s) se repetem "
            f"(até {rstats['max_rows_per_key']} linhas por chave)"
        )
    if need_left_unique and lstats["duplicated_keys"]:
        problems.append(
            f"lado esquerdo deveria ser único, mas {lstats['duplicated_keys']:,} chave(s) se repetem "
            f"(até {lstats['max_rows_per_key']} linhas por chave)"
        )
    if max_fan_out is not None and fan_out > max_fan_out:
        problems.append(f"fan-out {fan_out:.3f}x acima do limite {max_fan_out}x")
    if max_unmatched_ratio is not None and unmatched_ratio > max_unmatched_ratio:
        problems.append(
            f"{unmatched_ratio:.1%} das linhas da esquerda sem correspondência "
            f"(limite {max_unmatched_ratio:.1%})"
        )

    details = {
        "on": keys, "expected": expected, "left": lstats, "right": rstats,
        "left_rows": left_rows, "rows_after_left_join": int(joined_rows),
        "fan_out_ratio": round(fan_out, 6), "extra_rows": int(joined_rows - left_rows),
        "unmatched_left_rows": int(unmatched), "unmatched_ratio": round(unmatched_ratio, 6),
    }
    if problems:
        msg = "; ".join(problems) + (
            f". LEFT JOIN geraria {joined_rows:,} linhas a partir de {left_rows:,} ({fan_out:.3f}x)."
        )
        status = Status.WARN if severity == "warn" else Status.FAIL
    else:
        msg = f"cardinalidade {expected} ok ({left_rows:,} -> {joined_rows:,} linhas, {unmatched_ratio:.1%} sem par)"
        status = Status.PASS
    return CheckResult(name=name, check="join", status=status, message=msg, details=details)
