"""Renderização dos resultados: console, JSON e Markdown."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

from .checks_join import EXPECTED
from .result import CheckResult, Status

_TAG = {Status.PASS: "PASS", Status.WARN: "WARN", Status.FAIL: "FAIL", Status.ERROR: "ERR "}
_EMOJI = {Status.PASS: "✅", Status.WARN: "⚠️", Status.FAIL: "❌", Status.ERROR: "💥"}
_COLOR = {Status.PASS: "32", Status.WARN: "33", Status.FAIL: "31", Status.ERROR: "35"}


def summary(results: list[CheckResult]) -> dict[str, int]:
    c = Counter(r.status.value for r in results)
    return {s.value: c.get(s.value, 0) for s in Status} | {"total": len(results)}


def to_console(results: list[CheckResult], color: bool = False) -> str:
    lines = []
    for r in results:
        tag = f"[{_TAG[r.status]}]"
        if color:
            tag = f"\033[{_COLOR[r.status]}m{tag}\033[0m"
        lines.append(f"{tag} {r.name}: {r.message}")
    s = summary(results)
    lines.append("")
    lines.append(f"{s['total']} checks: {s['pass']} pass, {s['warn']} warn, {s['fail']} fail, {s['error']} error")
    return "\n".join(lines)


def to_json(results: list[CheckResult]) -> str:
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "summary": summary(results),
        "results": [r.to_dict() for r in results],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _md_cell(text: str) -> str:
    """Texto seguro para uma célula de tabela Markdown.

    Mensagens de erro do DuckDB vêm com várias linhas ("Did you mean...", "LINE 2: ..."); uma
    quebra de linha crua encerraria a linha da tabela e bagunçaria o relatório.
    """
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return "<br>".join(lines).replace("|", "\\|")


def to_markdown(results: list[CheckResult]) -> str:
    s = summary(results)
    out = [
        "# 🛡️ Relatório data-guardrails", "",
        f"**{s['total']} checks** — ✅ {s['pass']} · ⚠️ {s['warn']} · ❌ {s['fail']} · 💥 {s['error']}", "",
        "| Status | Check | Tipo | Detalhe |", "|---|---|---|---|",
    ]
    for r in results:
        out.append(f"| {_EMOJI[r.status]} {r.status.value} | `{_md_cell(r.name)}` | {_md_cell(r.check)} "
                   f"| {_md_cell(r.message)} |")
    examples = [r for r in results if r.check == "join" and not r.passed and r.details]
    if examples:
        out += ["", "## 🔍 Chaves duplicadas (amostra)"]
        for r in examples:
            need = EXPECTED[r.details["expected"]]
            for side, required in zip(("left", "right"), need):
                ex = r.details[side]["examples"]
                if ex and required:
                    out.append(f"- `{r.name}` ({side}): " + ", ".join(
                        "{" + ", ".join(f"{k}={v}" for k, v in e.items()) + "}" for e in ex))
    return "\n".join(out) + "\n"
