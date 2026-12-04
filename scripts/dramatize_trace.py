# -*- coding: utf-8 -*-
"""Драматизация трейса: переписка рабочей команды из реального прогона агентов.

CLI: python scripts/dramatize_trace.py [--scenario scenarios/x.yaml]
читает docs/trace.json, пишет docs/chat.json (для render_chat.py).
Ядро (build_prompt/parse_line) живёт в backend/eval/dramatize.py - его же
используют API /chat и SSE-версия (scripts/live_chat.py).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.eval.dramatize import (  # noqa: E402
    DEFAULT_PERSONAS,
    build_prompt,
    facts_from_trace,
    documents_from_trace,
    normalize_chat,
    parse_chat,
)


async def main(trace_path: Path, out: Path, scenario: dict | None = None) -> None:
    import httpx

    d = json.loads(trace_path.read_text(encoding="utf-8"))
    calls = d["calls"]
    facts = facts_from_trace(calls, d["situation"], d.get("decision") or "",
                             d.get("validator_errors") or [], d.get("reasoning_log") or [])
    prompt = build_prompt(facts, scenario)

    async with httpx.AsyncClient(timeout=600) as client:
        r = await client.post("http://localhost:11434/api/generate", json={
            "model": "qwen2.5:7b",
            "prompt": prompt,
            "system": "Ты сценарист рабочих чатов. Пишешь естественно и кратко по-русски.",
            "stream": False,
            "options": {"seed": 42, "temperature": 0.8},
        })
        text = r.json()["response"].strip()

    personas = (scenario or {}).get("участники") or DEFAULT_PERSONAS
    docs = documents_from_trace(calls)
    if facts["финальное_решение"]:
        docs["Итоговое решение"] = facts["финальное_решение"]
    messages = normalize_chat(parse_chat(text), personas, set(docs), d["situation"])

    out.write_text(json.dumps({"messages": messages, "decision": facts["финальное_решение"],
                               "personas": personas},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Чат собран: {out} (сообщений: {len(messages)})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, default=Path("docs/trace.json"))
    parser.add_argument("--out", type=Path, default=Path("docs/chat.json"))
    parser.add_argument("--scenario", type=Path, default=None,
                        help="YAML-сценарий с участниками и опорами (scenarios/*.yaml)")
    args = parser.parse_args()
    scenario = None
    if args.scenario:
        import yaml

        scenario = yaml.safe_load(args.scenario.read_text(encoding="utf-8"))
    asyncio.run(main(args.trace, args.out, scenario))
