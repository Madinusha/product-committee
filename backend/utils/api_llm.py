"""Клиенты внешних LLM API (NLP-2026: OpenAI, Anthropic и совместимые).

OpenAI-совместимый протокол (chat/completions) поддерживают также OpenRouter,
DeepSeek, Groq и локальный llama.cpp/vLLM - базовый URL настраивается, поэтому
одна реализация закрывает весь класс провайдеров. Anthropic - свой /messages.

Ключи только через переменные окружения (LLM_API_KEY / ANTHROPIC_API_KEY) -
в .env, который gitignored. Все вызовы идут через пер_t-loop httpx-клиент
с retries на уровне Agent._call_llm.
"""
import logging
from typing import Any

import httpx

from backend.core.config import get_settings
from backend.core.exceptions import EngineUnavailableError

logger = logging.getLogger("backend.utils")


async def openai_compatible_generate(
    prompt: str, system: str | None = None, temperature: float = 0.7, seed: int = 42
) -> str:
    """Генерация через chat/completions (OpenAI, OpenRouter, DeepSeek, Groq...)."""
    settings = get_settings()
    if not settings.LLM_API_KEY:
        raise EngineUnavailableError("LLM_API_KEY не задан (внешний API недоступен)")
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    payload: dict[str, Any] = {
        "model": settings.LLM_API_MODEL,
        "messages": messages,
        "temperature": temperature,
        "seed": seed,
    }
    try:
        async with httpx.AsyncClient(timeout=settings.LLM_API_TIMEOUT) as client:
            response = await client.post(
                f"{settings.LLM_API_BASE.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise EngineUnavailableError(f"API LLM недоступен: {exc}") from exc
    if response.status_code != 200:
        raise EngineUnavailableError(
            f"API LLM вернул {response.status_code}: {response.text[:200]}"
        )
    data = response.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise EngineUnavailableError(f"API LLM: неожиданный формат ответа: {data}") from exc


async def anthropic_generate(
    prompt: str, system: str | None = None, temperature: float = 0.7, seed: int = 42
) -> str:
    """Генерация через Anthropic Messages API (seed эмулируем только температурой)."""
    settings = get_settings()
    if not settings.ANTHROPIC_API_KEY:
        raise EngineUnavailableError("ANTHROPIC_API_KEY не задан")
    try:
        async with httpx.AsyncClient(timeout=settings.LLM_API_TIMEOUT) as client:
            response = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": settings.ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": settings.LLM_API_MODEL,
                    "max_tokens": settings.HF_MAX_NEW_TOKENS,
                    "temperature": temperature,
                    **({"system": system} if system else {}),
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
    except httpx.HTTPError as exc:
        raise EngineUnavailableError(f"Anthropic недоступен: {exc}") from exc
    if response.status_code != 200:
        raise EngineUnavailableError(
            f"Anthropic вернул {response.status_code}: {response.text[:200]}"
        )
    data = response.json()
    try:
        return "".join(block["text"] for block in data["content"] if block.get("type") == "text")
    except (KeyError, TypeError) as exc:
        raise EngineUnavailableError(f"Anthropic: неожиданный формат ответа: {data}") from exc
