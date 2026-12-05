"""Роут трассировки рассуждений (NLP-2026: страница просмотра логов рассуждений).

POST /trace - прогон одной ситуации с перехватом всех LLM-вызовов:
промпты, сырые ответы, вердикты агентов. Долгий (CPU: минуты) - для
интерактивного исследования, не для батчей.

GET /trace/decisions, GET /trace/decisions/{id} - уже сохранённые трейсы
из журнала (страница «Лог рассуждений»): выбрать решение и посмотреть вход
и выход каждого агента. Доступны редакторам и админам, как сама страница.
"""
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.api.deps import SessionDep, require_roles
from backend.db.models import DecisionCache
from backend.eval.trace import run_traced_decision

router = APIRouter(prefix="/trace", tags=["trace"])

EditorDep = Annotated[object, Depends(require_roles("admin", "editor"))]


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


@router.get("/decisions")
async def list_traced(session: SessionDep, user: EditorDep,
                      limit: int = Query(100, ge=1, le=100)) -> dict:
    """Решения из журнала, у которых сохранён трейс (новые сверху)."""
    rows = (await session.execute(
        select(DecisionCache.id, DecisionCache.situation)
        .where(DecisionCache.trace_json.is_not(None))
        .order_by(DecisionCache.created_at.desc(), DecisionCache.id.desc())
        .limit(limit)
    )).all()
    return {"entries": [{"id": r.id, "situation": r.situation} for r in rows]}


@router.get("/decisions/{decision_id}")
async def stored_trace(decision_id: int, session: SessionDep, user: EditorDep) -> dict:
    """Сохранённый трейс решения: что получил на вход и что ответил каждый агент."""
    row = await session.get(DecisionCache, decision_id)
    if row is None or not row.trace_json:
        raise HTTPException(404, "Решение не найдено или трейс не сохранён")
    trace = json.loads(row.trace_json)
    return {
        "id": row.id,
        "situation": row.situation,
        "decision": row.decision,
        "eval_mode": row.eval_mode,
        "critic_score": row.critic_score,
        "calls": trace.get("calls") or [],
        "reasoning_log": trace.get("reasoning_log") or [],
        "validator_errors": trace.get("validator_errors") or [],
    }
