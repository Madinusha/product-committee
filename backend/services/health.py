"""Readiness-проверки внешних зависимостей (этап 8).

Каждая проверка возвращает "ok" | "down" и не должна бросать исключений:
/health обязан отвечать 503 с полным набором компонентов, а не падать.
"""
import logging

from backend.core.config import get_settings
from backend.db.engine import check_db

logger = logging.getLogger("backend.health")


async def check_db_component() -> str:
    return "ok" if await check_db() else "down"


async def check_ollama() -> str:
    """Ollama жива: GET /api/tags с коротким таймаутом."""
    from backend.utils.http_client import get_ollama_client

    try:
        response = await get_ollama_client().get("/api/tags", timeout=2.0)
        return "ok" if response.status_code == 200 else "down"
    except Exception as exc:
        logger.debug("Ollama недоступна: %s", exc)
        return "down"


async def check_qdrant() -> str:
    from backend.retrieval.qdrant import QdrantService

    return "ok" if await QdrantService().available() else "down"


async def check_redis() -> str:
    """Redis жив: PING (нужен Celery и кэш-инвалидация на этапах 10-11)."""
    try:
        import redis.asyncio as aioredis

        client = aioredis.from_url(
            get_settings().REDIS_URL, socket_connect_timeout=2, socket_timeout=2
        )
        try:
            return "ok" if await client.ping() else "down"
        finally:
            await client.aclose()
    except Exception as exc:
        logger.debug("Redis недоступен: %s", exc)
        return "down"


async def run_all_health_checks() -> dict[str, str]:
    """Все компоненты параллельно: даже полностью лежащий стенд отвечает быстро.

    return_exceptions=True: сбой внутри любой проверки - это компонент "down",
    а не 500 на /health.
    """
    import asyncio

    names = ("db", "ollama", "qdrant", "redis")
    results = await asyncio.gather(
        check_db_component(),
        check_ollama(),
        check_qdrant(),
        check_redis(),
        return_exceptions=True,
    )
    return {
        name: "down" if isinstance(result, Exception) else result
        for name, result in zip(names, results, strict=True)
    }


async def explain_failures(components: dict[str, str]) -> dict[str, str]:
    """Причина сбоя для каждого "down"-компонента (для /health и страницы состояния).

    Статусные проверки намеренно глотают исключения (чтобы /health не падал), поэтому
    причину собираем отдельно и только для упавших - повторным вызовом с перехватом.
    """
    reasons: dict[str, str] = {}
    for name, status in components.items():
        if status != "down" or name == "app":
            continue
        try:
            # ищем функцию по имени на момент вызова (а не ссылкой при импорте) -
            # так её можно подменить в тестах
            reasons[name] = await globals()[f"_why_{name}"]()
        except Exception as exc:  # noqa: BLE001 - текст исключения и есть причина
            reasons[name] = f"{type(exc).__name__}: {exc}"[:300]
    return reasons


async def _why_db() -> str:
    await check_db()
    return "база не отвечает на проверочный запрос"


async def _why_ollama() -> str:
    from backend.utils.http_client import get_ollama_client

    response = await get_ollama_client().get("/api/tags", timeout=2.0)
    return f"Ollama отвечает кодом {response.status_code}"


async def _why_qdrant() -> str:
    from backend.retrieval.qdrant import QdrantService

    await QdrantService().available()
    return "Qdrant не отвечает"


async def _why_redis() -> str:
    import redis.asyncio as aioredis

    client = aioredis.from_url(get_settings().REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
    try:
        await client.ping()
    finally:
        await client.aclose()
    return "Redis отвечает, но PING не подтверждён"
