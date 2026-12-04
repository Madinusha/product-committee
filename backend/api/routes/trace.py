"""Роут трассировки рассуждений (NLP-2026: страница просмотра логов рассуждений).

POST /trace - прогон одной ситуации с перехватом всех LLM-вызовов:
промпты, сырые ответы, вердикты агентов. Долгий (CPU: минуты) - для
интерактивного исследования, не для батчей.
"""
from pydantic import BaseModel, Field

from backend.api.deps import SessionDep
from backend.eval.trace import run_traced_decision
from fastapi import APIRouter

router = APIRouter(prefix="/trace", tags=["trace"])


class TraceRequest(BaseModel):
    situation: str = Field(min_length=10, max_length=4000)
    domain: str = "general"
    mode: str = "full"


@router.post("")
async def trace_decision(payload: TraceRequest, session: SessionDep) -> dict:
    """Полный трейс цикла агентов: промпты + ответы + итоги (аналог LangSmith)."""
    from backend.api.routes.decide import get_retriever

    return await run_traced_decision(
        session, payload.situation, payload.domain, payload.mode,
        retriever=get_retriever(),
    )
