"""Трассировка рассуждений агентов: полный цикл одной ситуации с промптами.

Перехватывает каждый LLM-вызов (Analyst/Critic/Editor): системный промпт,
пользовательский промпт и сырой ответ модели. Результат - JSON для рендера:
  python scripts/trace_decision.py --out docs/trace.json --domain b2b_saas
Нужен живой Ollama. Validator rule-based - его "рассуждение" это список
проверок, оно берётся из state после цикла.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.base import Agent
from backend.core.state import StateKeys
from backend.db.engine import get_session_factory, init_db

SITUATION = (
    "B2B SaaS: отток корпоративных клиентов вырос с 3% до 6% в месяц за два квартала, "
    "крупные аккаунты уходят после первых 60 дней из-за слабого онбординга. "
    "Команда 4 человека, срок один квартал. Цель: вернуть отток к 3%."
)


async def main(out: Path, domain: str, mode: str, situation: str | None = None) -> None:
    global SITUATION
    if situation:
        SITUATION = situation
    await init_db()
    trace: list[dict] = []

    orig = Agent._call_llm

    async def traced(self, prompt, system=None):
        response = await orig(self, prompt, system)
        trace.append({
            "agent": self.name,
            "system": system,
            "prompt": prompt,
            "response": response,
        })
        print(f"[трейс] {self.name}: {len(prompt)} симв. промпт -> {len(response)} симв. ответ", flush=True)
        return response

    Agent._call_llm = traced  # type: ignore[method-assign]
    try:
        from backend.api.routes.decide import get_retriever
        from backend.services.pipeline import safe_perform_decision

        async with get_session_factory()() as session:
            state, error = await safe_perform_decision(
                session, SITUATION, domain, mode=mode, retriever=get_retriever()
            )
    finally:
        Agent._call_llm = orig  # type: ignore[method-assign]

    if error is not None:
        print("Ошибка pipeline:", error.message)
        sys.exit(1)

    payload = {
        "situation": SITUATION,
        "domain": domain,
        "mode": mode,
        "calls": trace,
        "validator_errors": state.get(StateKeys.VALIDATOR_ERRORS) or [],
        "critic_score": state.get(StateKeys.CRITIC_SCORE),
        "critic_suggestions": state.get(StateKeys.CRITIC_SUGGESTIONS) or [],
        "reasoning_log": state.get(StateKeys.REASONING_LOG) or [],
        "decision": state.get(StateKeys.DECISION) or "",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Трейс сохранён: {out} (вызовов LLM: {len(trace)})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("docs/trace.json"))
    parser.add_argument("--domain", default="b2b_saas")
    parser.add_argument("--mode", default="full")
    parser.add_argument("--situation-file", type=Path, default=None,
                        help="текстовый файл с ситуацией (иначе встроенная)")
    args = parser.parse_args()
    situation = args.situation_file.read_text(encoding="utf-8").strip() if args.situation_file else None
    asyncio.run(main(args.out, args.domain, args.mode, situation))
