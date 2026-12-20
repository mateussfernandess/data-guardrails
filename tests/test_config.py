"""Erros no arquivo de config viram mensagem `erro: ...` (exit 2), não traceback."""
import pytest

from data_guardrails import load_config
from data_guardrails.cli import main


@pytest.mark.parametrize("text", [
    "- type: freshness\n  table: orders\n",   # esqueceu a chave `checks:` no topo
    "checks\n",                               # escalar em vez de mapeamento
])
def test_top_level_must_be_mapping(tmp_path, text):
    cfg = tmp_path / "c.yml"
    cfg.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="mapeamento"):
        load_config(cfg)


def test_invalid_yaml_syntax_is_value_error(tmp_path):
    cfg = tmp_path / "c.yml"
    cfg.write_text("checks:\n  - type: join\n   left: a\n", encoding="utf-8")  # indentação quebrada
    with pytest.raises(ValueError, match="YAML inválido"):
        load_config(cfg)


@pytest.mark.parametrize("text", ["- type: volume\n", "checks: [\n"])
def test_cli_bad_config_returns_2(tmp_path, capsys, text):
    cfg = tmp_path / "c.yml"
    cfg.write_text(text, encoding="utf-8")
    assert main(["run", str(cfg)]) == 2
    assert capsys.readouterr().err.startswith("erro: ")
