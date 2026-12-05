"""API беседы команды (NLP-2026, трассировка + фидбек): трейс -> живой чат.

- POST /chat {"cache_id": X}    - беседа по СОХРАНЁННОМУ решению (трейс из кэша,
                                  единственный LLM-вызов - драматизация;
                                  на CPU 2-8 мин, решение без трейса -> 404).
- POST /chat {"situation", ...} - полный цикл агентов + беседа.
- personas (опционально) - кастомные участники: [{"имя", "agent", "роль", "style"}].
- Ответ: {personas, messages, documents, decision} - рендерит Streamlit (стр. 12).

Реплики - LLM-пересказ по фактам прогона; documents - дословные ответы агентов.
"""
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.api.deps import SessionDep
from backend.db.models import DecisionCache
from backend.eval.dramatize import (
    DEFAULT_PERSONAS,
    build_prompt,
    documents_from_trace,
    facts_from_trace,
    normalize_chat,
    parse_chat,
)
from backend.eval.trace import run_traced_decision

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    cache_id: int | None = None  # беседа по сохранённому решению (трейс из кэша)
    situation: str | None = Field(default=None, max_length=4000)
    domain: str = "general"
    mode: str = "full"
    # кастомные участники; иначе - стандартный состав комитета
    personas: list[dict] | None = None
    force: bool = False  # пересобрать беседу заново, даже если готовая уже сохранена


async def _ollama_generate(prompt: str, system: str) -> str:
    """Один вызов локальной Ollama; 503, если она недоступна."""
    import httpx

    from backend.core.config import get_settings

    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=600) as client:
            r = await client.post(
                f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/generate",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "prompt": prompt,
                    "system": system,
                    "stream": False,
                    "options": {"seed": 42, "temperature": 0.8},
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(503, f"Ollama недоступна ({exc.__class__.__name__})") from exc
    if r.status_code != 200:
        raise HTTPException(503, f"Ollama недоступна ({r.status_code})")
    return r.json()["response"]


async def dramatize(
    facts: dict, personas: list[dict], expected_docs: set[str], situation: str,
) -> list[dict]:
    """Один LLM-вызов: факты трейса -> нормализованные реплики команды."""
    raw = await _ollama_generate(
        build_prompt(facts, {"участники": personas}),
        "Ты сценарист рабочих чатов. Пишешь естественно и кратко по-русски.",
    )
    return normalize_chat(parse_chat(raw), personas, expected_docs, situation)


@router.get("/personas")
async def default_personas() -> list[dict]:
    """Стандартный состав комитета (источник истины для конструктора в UI)."""
    return DEFAULT_PERSONAS


@router.post("")
async def chat(payload: ChatRequest, session: SessionDep) -> dict:
    """Беседа команды: из сохранённого решения (cache_id) или полный цикл."""
    personas = [p for p in (payload.personas or DEFAULT_PERSONAS) if p.get("имя")]
    if not personas:
        raise HTTPException(400, "Нужен хотя бы один участник с именем")
    calls: list[dict]
    situation: str
    decision: str
    validator_errors: list[dict]
    reasoning_log: list[str]

    if payload.cache_id is not None:
        row = (await session.execute(
            select(DecisionCache).where(DecisionCache.id == payload.cache_id)
        )).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, f"Решение cache_id={payload.cache_id} не найдено")
        if not row.trace_json:
            raise HTTPException(
                404, "У этого решения нет сохранённого трейса (оно создано до включения "
                     "трассировки); отправьте ситуацию в поле ниже"
            )
        saved = json.loads(row.trace_json)
        calls = saved.get("calls") or []
        situation = saved.get("situation") or row.situation or ""
        decision = row.decision
        validator_errors = saved.get("validator_errors") or []
        reasoning_log = saved.get("reasoning_log") or []
    elif payload.situation and len(payload.situation) >= 10:
        from backend.api.routes.decide import get_retriever

        traced = await run_traced_decision(
            session, payload.situation, payload.domain, payload.mode,
            retriever=get_retriever(),
        )
        if traced.get("error"):
            raise HTTPException(502, "Pipeline: " + traced["error"])
        calls = traced["trace"]
        situation = payload.situation
        decision = traced["decision"]
        validator_errors = traced["validator_errors"]
        reasoning_log = traced["reasoning_log"]
    else:
        raise HTTPException(400, "Нужен cache_id или situation (минимум 10 символов)")

    facts = facts_from_trace(calls, situation, decision, validator_errors, reasoning_log)
    documents = documents_from_trace(calls)
    if decision:
        documents["Итоговое решение"] = decision

    result = {
        "personas": personas,
        "messages": [],
        "documents": documents,
        "situation": situation,
        "decision": decision,
        "trace_calls": len(calls),
        "cached": False,
    }
    # готовая беседа отдаётся мгновенно - но только для стандартного состава участников:
    # с кастомными персонажами реплики пишутся заново
    stored = None
    if payload.cache_id is not None and not payload.personas and not payload.force and row.chat_json:
        stored = json.loads(row.chat_json)
    if stored and stored.get("messages"):
        result.update(messages=stored["messages"], cached=True)
        return result
    result["messages"] = await dramatize(facts, personas, set(documents), situation)
    if payload.cache_id is not None and not payload.personas:
        row.chat_json = json.dumps({"messages": result["messages"]}, ensure_ascii=False)
        await session.commit()
    return result
