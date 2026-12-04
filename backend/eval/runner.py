"""Раннер оценки для API и Celery: одна ячейка сетки (режим, размер выборки).

CLI-версия с чекпоинтами живёт в scripts/run_eval.py; здесь - компактное
ядро, которое переиспользуют HTTP-роут и фоновые задачи. Выборка одна и та
же (seed=42, первые N перемешанных) - результаты API и CLI сопоставимы.
"""
import json
import random
import time
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.state import StateKeys
from backend.eval.text_metrics import compute_text_metrics

DATASETS = Path("backend/data/datasets")
SEED = 42


def sample_situations(size: int) -> list[dict]:
    """Фиксированная выборка размера N из eval_set (вложенность 20<50<100).

    Беру ПРЕФИКС одной и той же перемешанной последовательности (seed=42):
    тогда выборка-20 - точный префикс выборки-50, а та - префикс 100.
    Сортировать индексы нельзя: сортировка смешивала бы множества, и 20
    переставала быть подмножеством 50 (поймано тестом nested).
    """
    eval_set = json.loads((DATASETS / "eval_set.json").read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    idx = list(range(len(eval_set)))
    rng.shuffle(idx)
    return [eval_set[i] for i in idx[:size]]


async def evaluate_sample(
    session: AsyncSession, mode: str, size: int, model_name: str = "qwen2.5:7b",
    with_bertscore: bool = False,
) -> dict:
    """Прогнать N ситуаций в режиме -> пары + текстовые метрики против эталонов."""
    from backend.api.routes.decide import get_retriever
    from backend.services.pipeline import safe_perform_decision

    items = sample_situations(size)
    started = time.monotonic()
    pairs: list[dict] = []
    for item in items:
        state, error = await safe_perform_decision(
            session, item["situation"], item.get("domain", "general"),
            mode=mode, retriever=get_retriever(),
        )
        pairs.append({
            "situation": item["situation"],
            "reference": item["reference_decision"],
            "decision": (state or {}).get(StateKeys.DECISION) or "",
            "critic_score": (state or {}).get(StateKeys.CRITIC_SCORE),
            "error": error.message if error else None,
        })
    elapsed = time.monotonic() - started
    decisions = [p["decision"] for p in pairs]
    references = [p["reference"] for p in pairs]
    metrics = compute_text_metrics(decisions, references, with_bertscore)
    return {"mode": mode, "sample_size": size, "model_name": model_name,
            "pairs": pairs, "metrics": metrics, "evaluation_time": round(elapsed, 1)}
