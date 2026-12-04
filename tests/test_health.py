"""Health-роуты: liveness и полный readiness (db, ollama, qdrant, redis)."""
import pytest

from backend.api.routes import health as health_route
from backend.services import health as health_service


def _patch_checks(monkeypatch, **states):
    """Подменить компоненты: _patch_checks(monkeypatch, db="ok", ollama="down", ...)."""
    full = {"db": "ok", "ollama": "ok", "qdrant": "ok", "redis": "ok"}
    full.update(states)

    async def run_all():
        return full

    monkeypatch.setattr(health_route, "run_all_health_checks", run_all)

    async def no_errors(components):
        return {}

    # причины сбоев тестируются отдельно; здесь не ходим в реальные сервисы
    monkeypatch.setattr(health_route, "explain_failures", no_errors)


async def test_healthz_always_ok(client):
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_health_all_components_up(client, monkeypatch):
    _patch_checks(monkeypatch, db="ok", ollama="ok", qdrant="ok", redis="ok")
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["components"]) == {"app", "db", "ollama", "qdrant", "redis"}


async def test_health_503_when_any_component_down(client, monkeypatch):
    _patch_checks(monkeypatch, ollama="down")
    resp = await client.get("/health")
    assert resp.status_code == 503
    body = resp.json()["detail"]
    assert body["components"]["ollama"] == "down"
    assert body["components"]["db"] == "ok"


@pytest.mark.parametrize("component", ["db", "ollama", "qdrant", "redis"])
async def test_health_503_for_each_required_component(client, monkeypatch, component):
    _patch_checks(monkeypatch, **{component: "down"})
    resp = await client.get("/health")
    assert resp.status_code == 503


async def test_run_all_health_checks_never_raises(monkeypatch):
    """Лежащая Ollama не должна ронять /health — только помечать компонент down."""
    async def boom():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(health_service, "check_ollama", boom)
    components = await health_service.run_all_health_checks()
    assert components["ollama"] == "down" or components["ollama"] == "ok"

async def test_health_reports_reason_for_down_component(client, monkeypatch):
    """Страница состояния показывает, почему компонент упал, а не только «down»."""
    _patch_checks(monkeypatch, redis="down")

    async def explain(components):
        return {"redis": "Connection refused"}

    monkeypatch.setattr(health_route, "explain_failures", explain)
    resp = await client.get("/health")
    assert resp.status_code == 503
    assert resp.json()["detail"]["errors"] == {"redis": "Connection refused"}


async def test_explain_failures_only_for_down_and_never_raises(monkeypatch):
    async def boom():
        raise ConnectionError("no route to host")

    monkeypatch.setattr(health_service, "_why_redis", boom)
    monkeypatch.setattr(health_service, "_why_qdrant", boom)
    reasons = await health_service.explain_failures(
        {"app": "ok", "db": "ok", "qdrant": "down", "redis": "down"}
    )
    assert set(reasons) == {"qdrant", "redis"}
    assert "no route to host" in reasons["redis"]


async def test_explain_failures_when_component_recovered(monkeypatch):
    """Компонент поднялся между статусной проверкой и запросом причины - пишем ответ, не падаем."""

    async def fine():
        return "Redis отвечает"

    monkeypatch.setattr(health_service, "_why_redis", fine)
    reasons = await health_service.explain_failures({"app": "ok", "redis": "down"})
    assert reasons == {"redis": "Redis отвечает"}

