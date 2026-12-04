"""API оценки качества (NLP-2026, этап 13): запуск, сравнение, история.

- POST /evaluate          - синхронная оценка (model, mode, sample_size);
                            результат пишется в evaluation_results.
- POST /evaluate/batch    - пакетная оценка через Celery (несколько размеров/режимов).
- GET  /evaluate/compare  - сравнение режимов по сохранённым результатам.
- GET  /evaluate/history  - история сохранённых прогонов.
"""
import json

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.api.deps import SessionDep
from backend.db.models import EvaluationResult, ModelComparison
from backend.eval.runner import evaluate_sample

router = APIRouter(prefix="/evaluate", tags=["evaluation"])


class EvaluateRequest(BaseModel):
    mode: str = "full"
    sample_size: int = Field(default=5, ge=1, le=100)
    model_name: str = "qwen2.5:7b"
    with_bertscore: bool = False


class EvaluateResponse(BaseModel):
    id: int
    mode: str
    sample_size: int
    model_name: str
    metrics: dict
    evaluation_time: float


class BatchRequest(BaseModel):
    sample_sizes: list[int] = Field(default_factory=lambda: [20])
    modes: list[str] = Field(default_factory=lambda: ["baseline", "full"])
    model_name: str = "qwen2.5:7b"


@router.post("", response_model=EvaluateResponse)
async def run_evaluation(
    payload: EvaluateRequest, session: SessionDep
) -> EvaluateResponse:
    """Синхронная оценка; для больших выборок используйте /evaluate/batch (Celery)."""
    if payload.sample_size > 10:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Синхронный запуск ограничен выборкой <= 10 (CPU-инференс долгий); "
            "большие - через POST /evaluate/batch",
        )
    result = await evaluate_sample(
        session, payload.mode, payload.sample_size,
        payload.model_name, payload.with_bertscore,
    )
    row = EvaluationResult(
        model_name=payload.model_name,
        mode=payload.mode,
        sample_size=payload.sample_size,
        metrics_json=json.dumps(result["metrics"], ensure_ascii=False),
        evaluation_time=result["evaluation_time"],
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return EvaluateResponse(
        id=row.id, mode=row.mode, sample_size=row.sample_size,
        model_name=row.model_name, metrics=result["metrics"],
        evaluation_time=result["evaluation_time"],
    )


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED)
async def run_batch(payload: BatchRequest) -> dict:
    """Пакетная оценка в фоне (Celery); задача пишет в evaluation_results."""
    from backend.worker.tasks import evaluate_model_task

    task = evaluate_model_task.delay(
        modes=payload.modes,
        sample_sizes=payload.sample_sizes,
        model_name=payload.model_name,
    )
    return {"task_id": task.id, "status": "принято",
            "modes": payload.modes, "sample_sizes": payload.sample_sizes}


@router.get("/compare")
async def compare(
    models: str, sample_size: int, session: SessionDep
) -> dict:
    """Сравнение по сохранённым результатам: models = mode1,mode2,...

    winner - режим с наибольшим средним нормированным рангом по метрикам.
    """
    names = [m.strip() for m in models.split(",") if m.strip()]
    if len(names) < 2:
        raise HTTPException(400, "нужно минимум два режима: ?models=baseline,full")
    rows = (
        await session.execute(
            select(EvaluationResult).where(
                EvaluationResult.mode.in_(names),
                EvaluationResult.sample_size == sample_size,
            )
        )
    ).scalars().all()
    by_mode: dict[str, dict] = {}
    for r in rows:
        by_mode.setdefault(r.mode, json.loads(r.metrics_json))
    missing = [m for m in names if m not in by_mode]
    if missing:
        raise HTTPException(
            404, f"нет сохранённых результатов: {', '.join(missing)} "
                 f"(sample_size={sample_size}); сначала POST /evaluate"
        )

    keys = [k for k in next(iter(by_mode.values())) if k]
    # ранг режима по каждой метрике (больше = лучше для всех наших метрик)
    scores = {
        mode: sum(
            sorted(values, key=lambda m: m.get(k) or -1).index(values) + 1
            for k in keys
        )
        for mode, values in by_mode.items()
    }
    winner = max(scores, key=scores.get)
    comp = ModelComparison(
        models_compared=json.dumps(names),
        sample_size=sample_size,
        results_json=json.dumps(by_mode, ensure_ascii=False),
        winner=winner,
    )
    session.add(comp)
    await session.commit()
    return {"sample_size": sample_size, "results": by_mode,
            "rank_scores": scores, "winner": winner}


@router.get("/history")
async def history(session: SessionDep, limit: int = 50) -> dict:
    """Последние сохранённые результаты оценки."""
    rows = (
        await session.execute(
            select(EvaluationResult).order_by(EvaluationResult.id.desc()).limit(limit)
        )
    ).scalars().all()
    return {"entries": [
        {
            "id": r.id, "model_name": r.model_name, "mode": r.mode,
            "sample_size": r.sample_size,
            "metrics": json.loads(r.metrics_json),
            "evaluation_time": r.evaluation_time,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]}
