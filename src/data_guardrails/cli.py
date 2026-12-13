"""CLI: `data-guardrails run checks.yml` e `data-guardrails demo-db`."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import duckdb

from . import __version__
from .report import to_console, to_json, to_markdown
from .runner import exit_code, load_config, run_suite


def _cmd_run(args) -> int:
    cfg = load_config(args.config)
    if args.database:
        cfg["database"] = args.database
    results = run_suite(cfg)
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    print(to_console(results, color=color))
    for path, render in ((args.json, to_json), (args.markdown, to_markdown)):
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(render(results), encoding="utf-8")
            print(f"relatório salvo em {path}")
    return exit_code(results, fail_on_warn=args.fail_on_warn)


def _cmd_demo(args) -> int:
    from .demo import build_demo_db
    path = build_demo_db(args.output, seed=args.seed)
    print(f"banco de demonstração criado em {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="data-guardrails", description=__doc__)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="executa uma suíte de checks definida em YAML")
    r.add_argument("config", help="arquivo YAML com os checks")
    r.add_argument("--database", help="sobrescreve o 'database' da config")
    r.add_argument("--json", help="salva relatório JSON neste caminho")
    r.add_argument("--markdown", "--md", dest="markdown", help="salva relatório Markdown neste caminho")
    r.add_argument("--fail-on-warn", action="store_true", help="exit code 1 também para WARN")
    r.set_defaults(func=_cmd_run)

    d = sub.add_parser("demo-db", help="gera o banco DuckDB sintético de exemplo")
    d.add_argument("-o", "--output", default="examples/demo.duckdb")
    d.add_argument("--seed", type=int, default=42)
    d.set_defaults(func=_cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # acentos no console do Windows
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, duckdb.Error) as exc:  # ex.: banco travado ou corrompido
        print(f"erro: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
