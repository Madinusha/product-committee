"""Сборка FastAPI-приложения."""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.core.config import get_settings
from backend.core.exceptions import (
    CommitteeException,
    EngineFallbackTriggeredError,
    EngineUnavailableError,
    InsufficientRoleError,
    InvalidCredentialsError,
    NotFoundError,
    PipelineError,
    StateConflictError,
    UnknownDomainError,
    UnknownEvalModeError,
    UserExistsError,
    WeakPasswordError,
)
from backend.core.logging import setup_logging

settings = get_settings()
setup_logging(settings)
logger = logging.getLogger("backend.api")

# Маппинг иерархии исключений на HTTP-статусы (централизованно, без try/except в роутах)
_STATUS_BY_EXCEPTION: dict[type[CommitteeException], int] = {
    WeakPasswordError: 400,
    UnknownEvalModeError: 400,
    UnknownDomainError: 400,
    InvalidCredentialsError: 401,
    InsufficientRoleError: 403,
    UserExistsError: 409,
    NotFoundError: 404,
    StateConflictError: 409,
    EngineUnavailableError: 502,  # Ollama/HF недоступны
    EngineFallbackTriggeredError: 502,
    PipelineError: 503,  # подсистема не подключена (например retrieval)
}


def create_app() -> FastAPI:
    app = FastAPI(title=settings.APP_NAME, version="0.1.0")

    @app.exception_handler(CommitteeException)
    async def committee_exception_handler(request: Request, exc: CommitteeException) -> JSONResponse:
        status_code = _STATUS_BY_EXCEPTION.get(type(exc), 500)
        logger.warning("%s -> %d: %s", type(exc).__name__, status_code, exc.message)
        return JSONResponse(status_code=status_code, content={"detail": exc.message, "details": exc.details})

    from backend.api.routes import admin, auth, chat, decide, evaluate, health, hitl, roles, trace

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(decide.router)
    app.include_router(hitl.router)
    app.include_router(admin.router)
    app.include_router(evaluate.router)  # этап 13 (NLP-2026): /evaluate, /compare, /history
    app.include_router(trace.router)  # трассировка рассуждений (аналог LangSmith)
    app.include_router(chat.router)  # беседа команды: трейс -> живой чат
    app.include_router(roles.router)  # заявки на роли и их подтверждение
    return app


app = create_app()
