# -*- coding: utf-8 -*-
"""Рендер трейса рассуждений (docs/trace.json) в HTML с раскрывающимися промптами."""
import html
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

AGENT_COLORS = {
    "analyst": "#2563eb",
    "critic": "#b91c1c",
    "editor": "#15803d",
    "supervisor": "#7c3aed",
}


def block(title: str, color: str, inner: str, open_: bool = False) -> str:
    return (
        f'<details open style="border-left:4px solid {color};margin:14px 0;'
        f'background:#fafafa;border-radius:6px;padding:8px 14px;">'
        f"<summary style=\"cursor:pointer;font-weight:600;color:{color}\">{html.escape(title)}</summary>"
        f"{inner}</details>"
    )


def pre(text: str) -> str:
    return (
        '<pre style="white-space:pre-wrap;background:#fff;border:1px solid #e5e7eb;'
        'border-radius:6px;padding:10px;font-size:13px;">' + html.escape(text) + "</pre>"
    )


def sub(label: str, text: str, open_: bool = False) -> str:
    return (
        f'<details {"open" if open_ else ""} style="margin:8px 0;">'
        f"<summary style=\"cursor:pointer;color:#555\">{html.escape(label)}</summary>"
        + pre(text) + "</details>"
    )


d = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/trace.json").read_text(encoding="utf-8"))

parts = [f"<h1>Рассуждения агентов: полный трейс</h1>",
         f"<p><b>Ситуация:</b> {html.escape(d['situation'])}</p>",
         f"<p><b>Режим:</b> {html.escape(d['mode'])} | <b>Домен:</b> {html.escape(d['domain'])} "
         f"| <b>Оценка Critic:</b> {d['critic_score']}/10 | Вызовов LLM: {len(d['calls'])}</p>",
         "<hr>"]

for i, call in enumerate(d["calls"], 1):
    color = AGENT_COLORS.get(call["agent"], "#334155")
    inner = ""
    if call.get("system"):
        inner += sub(f"Системный промпт ({len(call['system'])} симв.)", call["system"])
    inner += sub(f"Промпт ({len(call['prompt'])} симв.)", call["prompt"])
    inner += sub(f"Сырой ответ модели ({len(call['response'])} симв.)", call["response"], open_=True)
    parts.append(block(f"{i}. {call['agent'].upper()}", color, inner))

ve = d.get("validator_errors") or []
ve_html = ("<p>Нарушений нет - проверка пройдена</p>" if not ve else
           "<ul>" + "".join(f"<li><code>{html.escape(e.get('code','?'))}</code>: "
                            f"{html.escape(e.get('message',''))}</li>" for e in ve) + "</ul>")
parts.append(block("VALIDATOR (rule-based, без LLM): результат проверки", "#0f766e", ve_html))

cs = d.get("critic_suggestions") or []
cs_html = ("<p>Замечаний нет</p>" if not cs else
           "<ol>" + "".join(f"<li>{html.escape(s)}</li>" for s in cs) + "</ol>")
parts.append(block("CRITIC: замечания для Editor", AGENT_COLORS["critic"], cs_html))

parts.append(block("SUPERVISOR: протокол цикла (reasoning_log)", AGENT_COLORS["supervisor"],
                   "<ol>" + "".join(f"<li>{html.escape(l)}</li>" for l in d["reasoning_log"]) + "</ol>"))
parts.append(block("ИТОГОВОЕ РЕШЕНИЕ", "#111827", pre(d["decision"])))

page = ("<!doctype html><html><head><meta charset='utf-8'><title>Трейс рассуждений агентов</title></head>"
        "<body style='font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:920px;"
        "margin:40px auto;padding:0 24px;color:#1a1a2e;line-height:1.6;'>"
        + "".join(parts) + "</body></html>")
Path(sys.argv[2] if len(sys.argv) > 2 else "docs/trace.html").write_text(page, encoding="utf-8")
print("OK")
