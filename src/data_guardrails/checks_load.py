"""Checks de carga: freshness (atraso da última carga) e volume (queda brusca de linhas)."""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

import duckdb
import pandas as pd

from ._sql import Source, connect, qident, relation
from .result import CheckResult, Status

_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_PERIODS = {"hour": "h", "day": "D"}


def parse_duration(value: str | int | float | timedelta) -> timedelta:
    """'90m', '24h', '2d', '1d12h' ou número de segundos -> timedelta."""
    if isinstance(value, timedelta):
        return value
    if isinstance(value, (int, float)):
        return timedelta(seconds=value)
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([smhdw])", value.strip().lower())
    if not parts or "".join(n + u for n, u in parts) != re.sub(r"\s+", "", value.lower()):
        raise ValueError(f"duração inválida: {value!r} (use ex.: 30m, 24h, 2d)")
    return sum((timedelta(**{_UNITS[u]: float(n)}) for n, u in parts), timedelta())


def _status(ok: bool, severity: str) -> Status:
    if ok:
        return Status.PASS
    return Status.WARN if severity == "warn" else Status.FAIL


def _to_naive(ts) -> datetime:
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts.to_pydatetime()


def check_freshness(
    table: Source,
    ts_col: str,
    max_lag: str | int | float | timedelta,
    *,
    con: duckdb.DuckDBPyConnection | None = None,
    now: datetime | str | None = None,
    name: str | None = None,
    severity: str = "error",
) -> CheckResult:
    """Falha se MAX(ts_col) estiver mais atrasado que `max_lag` em relação a `now`."""
    con = connect(con)
    rel = relation(con, table)
    lag_limit = parse_duration(max_lag)
    now = _to_naive(now) if now is not None else datetime.now()
    label = table if isinstance(table, str) else "dataframe"
    name = name or f"freshness {label}.{ts_col}"

    last, rows = con.execute(f"SELECT MAX({qident(ts_col)}), COUNT(*) FROM {rel}").fetchone()
    if last is None:
        return CheckResult(name, "freshness", _status(False, severity),
                           f"nenhum valor em {ts_col} ({rows} linhas) — tabela vazia?",
                           {"rows": int(rows), "max_lag": str(lag_limit)})
    last = _to_naive(last)
    lag = now - last
    ok = lag <= lag_limit
    details = {
        "last_value": last.isoformat(), "now": now.isoformat(),
        "lag_seconds": int(lag.total_seconds()), "lag": str(lag),
        "max_lag": str(lag_limit), "rows": int(rows),
    }
    msg = (f"última carga em {last:%Y-%m-%d %H:%M}, atraso {lag} "
           f"({'dentro' if ok else 'acima'} do limite {lag_limit})")
    return CheckResult(name, "freshness", _status(ok, severity), msg, details)


def evaluate_volume(
    counts: pd.Series,
    *,
    z_threshold: float = 3.0,
    min_ratio: float | None = 0.5,
    direction: str = "drop",
) -> dict:
    """Compara o último ponto de `counts` com o histórico (todos os pontos anteriores).

    Retorna dict com média, desvio, z-score, razão e se é anomalia.
    direction: "drop" (só quedas) ou "both" (quedas e picos).
    """
    if len(counts) < 3:
        raise ValueError("histórico insuficiente: precisa de pelo menos 2 períodos + o atual")
    current = float(counts.iloc[-1])
    hist = counts.iloc[:-1].astype(float)
    mean, std = float(hist.mean()), float(hist.std(ddof=1))
    if std > 0:
        z = (current - mean) / std
    else:
        z = 0.0 if current == mean else math.copysign(math.inf, current - mean)
    ratio = current / mean if mean else (1.0 if current == 0 else math.inf)

    reasons = []
    if z < -z_threshold:
        reasons.append(f"z-score {z:.2f} < -{z_threshold}")
    if direction == "both" and z > z_threshold:
        reasons.append(f"z-score {z:.2f} > {z_threshold}")
    if min_ratio is not None and ratio < min_ratio:
        reasons.append(f"volume {ratio:.0%} da média (mínimo {min_ratio:.0%})")
    return {
        "current": current, "mean": round(mean, 3), "std": round(std, 3),
        "z_score": round(z, 3) if math.isfinite(z) else z,
        "ratio": round(ratio, 4) if math.isfinite(ratio) else ratio,
        "anomaly": bool(reasons), "reasons": reasons,
    }


def check_volume(
    table: Source,
    ts_col: str,
    *,
    con: duckdb.DuckDBPyConnection | None = None,
    period: str = "day",
    lookback: int = 14,
    z_threshold: float = 3.0,
    min_ratio: float | None = 0.5,
    direction: str = "drop",
    now: datetime | str | None = None,
    name: str | None = None,
    severity: str = "error",
) -> CheckResult:
    """Conta linhas por período (hora/dia) e acusa queda brusca no último período completo.

    O período avaliado é o último período *fechado* antes de `now` (ex.: ontem, para
    period="day"). Períodos sem nenhuma linha contam como zero — então uma tabela que
    parou de carregar também dispara este check.
    """
    if period not in _PERIODS:
        raise ValueError(f"period deve ser um de {sorted(_PERIODS)}")
    con = connect(con)
    rel = relation(con, table)
    freq = _PERIODS[period]
    now = pd.Timestamp(_to_naive(now) if now is not None else datetime.now())
    end = now.floor(freq)                      # início do período corrente (aberto)
    start = end - lookback * pd.Timedelta(1, freq) - pd.Timedelta(1, freq)
    label = table if isinstance(table, str) else "dataframe"
    name = name or f"volume {label} por {period}"

    ts = qident(ts_col)
    col_type = con.execute(f"DESCRIBE SELECT {ts} FROM {rel}").fetchone()[1]
    if col_type.upper().startswith("TIMESTAMP WITH TIME ZONE"):
        # Como no freshness: compara em UTC sem fuso. Sem isso, os buckets com fuso
        # não casavam com o índice sem fuso e todo período contava zero (PASS falso).
        ts = f"timezone('UTC', {ts})"
    df = con.execute(
        f"""SELECT date_trunc('{period}', {ts}) AS bucket, COUNT(*) AS n
            FROM {rel} WHERE {ts} >= ? AND {ts} < ?
            GROUP BY 1""",
        [start.to_pydatetime(), end.to_pydatetime()],
    ).df()
    idx = pd.date_range(start, end, freq=freq, inclusive="left")
    counts = (df.assign(bucket=pd.to_datetime(df["bucket"]))
                .set_index("bucket")["n"].reindex(idx, fill_value=0))
    stats = evaluate_volume(counts, z_threshold=z_threshold, min_ratio=min_ratio, direction=direction)
    evaluated = idx[-1]
    details = {
        **stats, "period": period, "evaluated_period": evaluated.isoformat(),
        "lookback": lookback, "z_threshold": z_threshold, "min_ratio": min_ratio,
        "history": {k.isoformat(): int(v) for k, v in counts.items()},
    }
    if stats["anomaly"]:
        msg = (f"{int(stats['current']):,} linhas em {evaluated:%Y-%m-%d %H:%M} vs média "
               f"{stats['mean']:,.0f} — " + "; ".join(stats["reasons"]))
    else:
        msg = (f"{int(stats['current']):,} linhas em {evaluated:%Y-%m-%d %H:%M} "
               f"(média {stats['mean']:,.0f}, z={stats['z_score']})")
    return CheckResult(name, "volume", _status(not stats["anomaly"], severity), msg, details)
