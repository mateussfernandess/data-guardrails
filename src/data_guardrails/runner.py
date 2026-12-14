"""Carrega a suíte YAML e executa os checks contra um banco DuckDB."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import yaml

from .checks_join import check_join
from .checks_load import check_freshness, check_volume
from .result import CheckResult, Status

CHECKS = {"join": check_join, "freshness": check_freshness, "volume": check_volume}
REQUIRED = {"join": ("left", "right", "on"), "freshness": ("table", "ts_col", "max_lag"),
            "volume": ("table", "ts_col")}
SEVERITIES = {"error", "warn"}


def load_config(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(cfg.get("checks"), list) or not cfg["checks"]:
        raise ValueError(f"{path}: a config precisa de uma lista 'checks'")
    db = cfg.get("database")
    if db and db != ":memory:" and not Path(db).is_absolute():
        cfg["database"] = str((path.parent / db).resolve())
    return cfg


def _run_one(con, spec: dict[str, Any], now) -> CheckResult:
    if not isinstance(spec, dict):  # ex.: "- freshness" em vez de "- type: freshness"
        return CheckResult("?", "?", Status.ERROR,
                           f"ValueError: cada item de 'checks' deve ser um mapeamento, recebido {spec!r}")
    spec = dict(spec)
    if True in spec:  # YAML 1.1 lê a chave `on:` como booleano True
        spec["on"] = spec.pop(True)
    if "keys" in spec:
        spec["on"] = spec.pop("keys")
    kind = spec.pop("type", None)
    name = spec.get("name") or kind or "?"
    try:
        if kind not in CHECKS:
            raise ValueError(f"tipo de check desconhecido: {kind!r} (use {sorted(CHECKS)})")
        missing = [k for k in REQUIRED[kind] if k not in spec]
        if missing:
            raise ValueError(f"parâmetros obrigatórios ausentes: {missing}")
        if spec.get("severity", "error") not in SEVERITIES:  # ex.: "warning" viraria FAIL em silêncio
            raise ValueError(f"severity inválida: {spec['severity']!r} (use {sorted(SEVERITIES)})")
        if kind in ("freshness", "volume") and now is not None:
            spec.setdefault("now", now)
        return CHECKS[kind](con=con, **spec)
    except Exception as exc:  # erro de config/SQL vira resultado ERROR, não derruba a suíte
        return CheckResult(name, kind or "?", Status.ERROR, f"{type(exc).__name__}: {exc}")


def run_suite(cfg: dict[str, Any], con: duckdb.DuckDBPyConnection | None = None) -> list[CheckResult]:
    """Executa todos os checks da config. `now` opcional na config fixa o relógio (útil p/ demos)."""
    own = con is None
    if own:
        con = duckdb.connect(cfg.get("database", ":memory:"), read_only=cfg.get("database", ":memory:") != ":memory:")
    try:
        return [_run_one(con, spec, cfg.get("now")) for spec in cfg["checks"]]
    finally:
        if own:
            con.close()


def exit_code(results: list[CheckResult], fail_on_warn: bool = False) -> int:
    bad = {Status.FAIL, Status.ERROR} | ({Status.WARN} if fail_on_warn else set())
    return 1 if any(r.status in bad for r in results) else 0
