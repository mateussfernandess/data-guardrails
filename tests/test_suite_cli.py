import json
from pathlib import Path

import pytest
import yaml

from data_guardrails import Status, load_config, run_suite
from data_guardrails.cli import main

EXAMPLES = Path(__file__).parent.parent / "examples"


def _cfg(name, db):
    cfg = load_config(EXAMPLES / name)
    cfg["database"] = str(db)
    return cfg


def test_ok_suite_all_pass(demo_db):
    results = run_suite(_cfg("checks_ok.yml", demo_db))
    assert [r.status for r in results] == [Status.PASS] * len(results)


def test_broken_suite_detects_every_scenario(demo_db):
    results = {r.name: r for r in run_suite(_cfg("checks_broken.yml", demo_db))}
    assert results["pedidos x historico de clientes"].status == Status.FAIL
    assert results["pedidos x itens (assumido 1:1)"].details["fan_out_ratio"] > 2
    assert results["pagamentos atualizados"].status == Status.FAIL
    assert results["volume diário de pagamentos"].status == Status.WARN
    assert results["volume diário de eventos (carga parcial)"].status == Status.FAIL


def test_config_errors_become_error_results(tmp_path, demo_db):
    cfg = tmp_path / "c.yml"
    cfg.write_text(yaml.safe_dump({"database": str(demo_db), "checks": [
        {"name": "x", "type": "nope"},
        {"name": "y", "type": "freshness", "table": "orders"},
        {"name": "z", "type": "freshness", "table": "nao_existe", "ts_col": "t", "max_lag": "1h"},
    ]}), encoding="utf-8")
    assert [r.status for r in run_suite(load_config(cfg))] == [Status.ERROR] * 3


def test_non_mapping_check_entry_is_error_not_crash(tmp_path, demo_db):
    cfg = tmp_path / "c.yml"
    cfg.write_text(yaml.safe_dump({"database": str(demo_db), "checks": [
        "freshness",
        None,
        {"name": "ok?", "type": "nope"},
    ]}), encoding="utf-8")
    results = run_suite(load_config(cfg))
    assert [r.status for r in results] == [Status.ERROR] * 3
    assert "mapeamento" in results[0].message


def test_cli_exit_codes_and_reports(tmp_path, demo_db, capsys):
    ok = main(["run", str(EXAMPLES / "checks_ok.yml"), "--database", str(demo_db)])
    assert ok == 0
    out_json, out_md = tmp_path / "r.json", tmp_path / "r.md"
    rc = main(["run", str(EXAMPLES / "checks_broken.yml"), "--database", str(demo_db),
               "--json", str(out_json), "--md", str(out_md)])
    assert rc == 1
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["summary"]["fail"] == 4 and payload["summary"]["warn"] == 1
    assert "Chaves duplicadas" in out_md.read_text(encoding="utf-8")
    assert "[FAIL]" in capsys.readouterr().out


def test_cli_fail_on_warn(tmp_path, demo_db):
    cfg = tmp_path / "w.yml"
    cfg.write_text(yaml.safe_dump({"database": str(demo_db), "now": "2026-06-30T09:00:00", "checks": [
        {"type": "volume", "table": "payments", "ts_col": "paid_at", "severity": "warn"}]}), encoding="utf-8")
    assert main(["run", str(cfg)]) == 0
    assert main(["run", str(cfg), "--fail-on-warn"]) == 1


def test_cli_missing_config_returns_2(tmp_path):
    assert main(["run", str(tmp_path / "nada.yml")]) == 2


def test_missing_database_raises_clear_error(tmp_path):
    cfg = {"database": str(tmp_path / "nao_existe.duckdb"), "checks": [{"type": "nope"}]}
    with pytest.raises(FileNotFoundError, match="banco DuckDB não encontrado"):
        run_suite(cfg)
    assert not (tmp_path / "nao_existe.duckdb").exists()


def test_cli_missing_database_returns_2_without_traceback(tmp_path, capsys):
    rc = main(["run", str(EXAMPLES / "checks_ok.yml"), "--database", str(tmp_path / "nao_existe.duckdb")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "banco DuckDB não encontrado" in err
    assert "Traceback" not in err


def test_cli_unreadable_database_returns_2(tmp_path, capsys):
    db = tmp_path / "corrompido.duckdb"
    db.write_bytes(b"isto nao e um banco duckdb" * 100)
    assert main(["run", str(EXAMPLES / "checks_ok.yml"), "--database", str(db)]) == 2
    assert capsys.readouterr().err.startswith("erro:")


def test_memory_database_still_default():
    assert run_suite({"checks": [{"type": "nope"}]})[0].status == Status.ERROR
