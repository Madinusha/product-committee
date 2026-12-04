"""Тесты системы оценки NLP-2026 (этап 13): текстовые метрики, раннер, API.

Метрики проверяются на детерминированных парах без LLM; API-тесты мокают
evaluate_sample (реальный прогон - минуты CPU, это не для unit-тестов).
"""
from unittest.mock import AsyncMock, patch

from backend.eval.runner import sample_situations
from backend.eval.text_metrics import (
    compute_text_metrics,
    exact_match,
    normalize,
)


# --- нормализация и EM ---

def test_normalize_collapses_ws_and_case():
    assert normalize("  Отток   8% ") == "отток 8%"


def test_exact_match_true_only_for_normalized_equal():
    assert exact_match("Отток 8%", "  отток  8% ") == 1.0
    assert exact_match("Отток 8%", "Отток 5%") == 0.0


# --- корпусные метрики на известных парах ---

def test_identical_texts_near_perfect_scores():
    ref = "Снизить отток с 8 до 5 процентов за квартал через онбординг"
    m = compute_text_metrics([ref], [ref])
    assert m["exact_match"] == 1.0
    assert m["bleu"] > 95  # дословное совпадение -> почти максимум
    assert m["chrf"] > 95
    assert m["rouge_l"] > 0.95


def test_disjoint_texts_low_scores():
    m = compute_text_metrics(
        ["запустить рекламу в соцсетях"],
        ["провести аудит воронки продаж"],
    )
    assert m["exact_match"] == 0.0
    assert m["rouge_l"] < 0.2


def test_metric_absent_library_returns_none_not_crash():
    # подменяем импорт-зависимость на отсутствующую: метрика = None, не падение
    import builtins

    real_import = builtins.__import__

    def no_sacrebleu(name, *args, **kwargs):
        if name == "sacrebleu":
            raise ImportError("no sacrebleu")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=no_sacrebleu):
        m = compute_text_metrics(["a b"], ["a b"])
    assert m["bleu"] is None
    assert m["rouge_l"] is not None  # остальные живут


def test_compute_metrics_length_mismatch_raises():
    import pytest

    with pytest.raises(ValueError):
        compute_text_metrics(["a"], ["a", "b"])


# --- фиксированная выборка ---

def test_sample_fixed_by_seed_and_nested():
    s20a = sample_situations(20)
    s20b = sample_situations(20)
    s50 = sample_situations(50)
    assert s20a == s20b  # детерминизм
    # вложенность: 20 входит в 50 (сортированные индексы -> префикс)
    assert s50[:20] == s20a


# --- API: синхронный /evaluate пишет результат в БД ---

async def test_api_evaluate_saves_result(client, db_session_factory):
    with patch("backend.api.routes.evaluate.evaluate_sample", new=AsyncMock(
        return_value={"mode": "full", "sample_size": 3, "model_name": "test",
                      "pairs": [], "metrics": {"bleu": 50.0, "chrf": 60.0},
                      "evaluation_time": 1.5}
    )):
        response = await client.post("/evaluate", json={"mode": "full", "sample_size": 3})
    assert response.status_code == 200
    body = response.json()
    assert body["metrics"]["bleu"] == 50.0
    assert body["id"] > 0

    # результат виден в истории
    history = await client.get("/evaluate/history")
    assert history.status_code == 200
    assert any(e["mode"] == "full" for e in history.json()["entries"])


async def test_api_evaluate_rejects_large_sync_sample(client):
    response = await client.post("/evaluate", json={"mode": "full", "sample_size": 50})
    assert response.status_code == 400  # большие - только через /batch (Celery)


async def test_api_compare_needs_saved_results(client):
    response = await client.get("/evaluate/compare", params={"models": "a,b", "sample_size": 20})
    assert response.status_code == 404
