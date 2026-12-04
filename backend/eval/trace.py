"""Трассировка рассуждений агентов: перехват каждого LLM-вызова конвейера.

trace_llm_calls() - async-контекст-менеджер: пока открыт, каждый вызов
Agent._call_llm попадает в список (агент, system-промпт, промпт, сырой ответ).
Используется /decide (трейс сохраняется в кэш), POST /trace, POST /chat.
"""
import asyncio
from contextlib import asynccontextmanager
from typing import Any

from backend.agents.base import Agent
from backend.core.state import StateKeys
from backend.services.pipeline import safe_perform_decision

# Патч Agent._call_llm глобален по классу: параллельные трассировки мешали бы
# друг другу (вложенные установки не раскручиваются), поэтому сериализуем их.
_lock_owner: asyncio.AbstractEventLoop | None = None
_lock: asyncio.Lock | None = None


def _trace_lock() -> asyncio.Lock:
    """Lock для текущего event loop (pytest-asyncio создаёт новый loop на тест)."""
    global _lock_owner, _lock
    loop = asyncio.get_running_loop()
    if _lock_owner is not loop:
        _lock_owner, _lock = loop, asyncio.Lock()
    return _lock


@asynccontextmanager
async def trace_llm_calls():
    """Собрать трейс всех LLM-вызовов внутри блока: `async with ... as calls`."""
    async with _trace_lock():
        calls: list[dict[str, Any]] = []
        original = Agent._call_llm

        async def traced(self, prompt, system=None):
            response = await original(self, prompt, system)
            calls.append({
                "agent": self.name,
                "system": system,
                "prompt": prompt,
                "response": response,
            })
            return response

        Agent._call_llm = traced  # type: ignore[method-assign]
        try:
            yield calls
        finally:
            Agent._call_llm = original  # type: ignore[method-assign]


async def run_traced_decision(
    session, situation: str, domain: str = "general", mode: str = "full",
    retriever=None,
) -> dict[str, Any]:
    """Прогнать цикл агентов с трассировкой.

    Возвращает {"trace": [вызовы], "state", "error", ...}; при сбое pipeline
    "error" - сообщение, "state" отсутствует.
    """
    async with trace_llm_calls() as trace:
        state, error = await safe_perform_decision(
            session, situation, domain, mode=mode, retriever=retriever
        )
    if error is not None:
        return {"trace": trace, "error": error.message}
    return {
        "trace": trace,
        "state": state,
        "validator_errors": state.get(StateKeys.VALIDATOR_ERRORS) or [],
        "critic_score": state.get(StateKeys.CRITIC_SCORE),
        "critic_suggestions": state.get(StateKeys.CRITIC_SUGGESTIONS) or [],
        "reasoning_log": state.get(StateKeys.REASONING_LOG) or [],
        "decision": state.get(StateKeys.DECISION) or "",
        "retrieval_backend": state.get(StateKeys.RETRIEVAL_BACKEND),
    }
