"""Pydantic-модели запросов/ответов API (этапы 2–4; decide/batch/ensemble — этап 9)."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=32)
    requested_role: str | None = None  # editor | admin | None (остаться user)
    # длина пароля проверяется в services.auth.validate_password (слабый -> 400, а не 422)
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    username: str
    role: str
    requested_roles: list[str] = []  # роли, по которым заявка ещё на рассмотрении
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class HealthResponse(BaseModel):
    status: str
    components: dict[str, str] = {}
    # причина сбоя для упавших компонентов (страница «Состояние системы»)
    errors: dict[str, str] = {}


# --- принятие решений (этап 9) ---


class DecideRequest(BaseModel):
    situation: str = Field(min_length=10, max_length=4000)
    domain: str = "general"
    decision_type: str | None = None
    mode: str | None = None  # None -> settings.EVAL_MODE


class DecideResponse(BaseModel):
    decision: str
    eval_mode: str
    domain: str
    critic_score: float | None = None
    validation_passed: bool | None = None
    stopped_reason: str | None = None
    iterations: int = 0
    engine_used: str | None = None
    engine_fallback: bool | None = None
    retrieval_backend: str | None = None
    cached: bool = False
    reasoning_log: list[str] = []
    validator_errors: list[dict] = []  # {code, message, term?}: что нашёл rule-based Validator
    critic_suggestions: list[str] = []  # реплики Critic: что он требует доработать


class MultiDecideRequest(BaseModel):
    """Одна ситуация - решения с позиций нескольких доменов."""

    situation: str = Field(min_length=10, max_length=4000)
    domains: list[str] = Field(min_length=1, max_length=5)
    decision_type: str | None = None
    mode: str | None = None


class MultiDecideResponse(BaseModel):
    results: list[DecideResponse]


class BatchItemResult(BaseModel):
    index: int
    status: str  # ok | error
    response: DecideResponse | None = None
    error: str | None = None


class BatchDecideRequest(BaseModel):
    items: list[DecideRequest] = Field(min_length=1, max_length=20)


class BatchDecideResponse(BaseModel):
    results: list[BatchItemResult]


class EnsembleDecideRequest(BaseModel):
    situation: str = Field(min_length=10, max_length=4000)
    domain: str
    decision_type: str | None = None
    mode: str | None = None
    variants: int = Field(default=3, ge=2, le=5)


class EnsembleVariant(BaseModel):
    decision: str
    critic_score: float | None = None


class EnsembleDecideResponse(BaseModel):
    best: EnsembleVariant
    variants: list[EnsembleVariant]


# --- Human-in-the-Loop (этап 10) ---


class HitlCreateRequest(BaseModel):
    situation: str = Field(min_length=10, max_length=4000)
    decision: str = Field(min_length=10, max_length=4000)
    domain: str = "general"
    decision_type: str | None = None
    critic_score: float | None = Field(default=None, ge=0, le=10)


class HitlEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    situation: str
    decision: str
    domain: str
    critic_score: float | None
    status: str
    comment: str | None = None  # обратная связь ревьюера (NLP-2026 feedback)
    reviewer_id: int | None
    created_at: datetime
    reviewed_at: datetime | None


class HitlListResponse(BaseModel):
    entries: list[HitlEntryResponse]


class HitlDecisionResponse(BaseModel):
    entry: HitlEntryResponse
    memory_case_created: bool


# --- admin CRUD (глоссарий, память кейсов, кэш) ---


class ImportReportResponse(BaseModel):
    created: int
    skipped: int
    errors: list[str]


class DeleteResponse(BaseModel):
    deleted: int


class GlossaryTermOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    term: str
    definition: str
    domain: str


class GlossaryListResponse(BaseModel):
    entries: list[GlossaryTermOut]


class MemoryCaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    situation: str
    decision: str
    outcome: str
    domain: str
    decision_type: str
    quality: int


class CasesListResponse(BaseModel):
    entries: list[MemoryCaseOut]


class CacheStatsResponse(BaseModel):
    entries: int
    total_hits: int
    avg_critic_score: float | None = None



class RoleRequestOut(BaseModel):
    """Заявка на роль в списке на подтверждение."""

    id: int
    user_id: int
    username: str
    email: str
    requested_role: str
    status: str
    created_at: datetime


class RoleRequestListResponse(BaseModel):
    entries: list[RoleRequestOut]


class RoleReviewResponse(BaseModel):
    id: int
    status: str
    user_id: int
    role: str  # роль пользователя после решения
