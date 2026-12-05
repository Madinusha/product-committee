"""ORM-модели (SQLAlchemy 2.0, Mapped).

Пять таблиц проекта: users, glossary, decision_memory, decisions_cache,
hitl_queue. id data-таблиц - детерминированные (SHA-256 от содержимого),
поэтому повторный импорт не создаёт дублей; create_all идемпотентен.
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(72))  # bcrypt <= 72 байт
    role: Mapped[str] = mapped_column(String(16), default="user", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GlossaryTerm(Base):
    """Термины продукт-менеджмента: подаются в промпт и проверяются Validator'ом."""

    __tablename__ = "glossary"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256(term)
    term: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    definition: Mapped[str] = mapped_column(Text)
    domain: Mapped[str] = mapped_column(String(32), default="general", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DecisionMemory(Base):
    """Память решений (аналог translation memory): кейс «ситуация -> решение -> результат»."""

    __tablename__ = "decision_memory"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256(situation + decision)
    situation: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)  # чем закончилось
    domain: Mapped[str] = mapped_column(String(32), index=True)
    decision_type: Mapped[str] = mapped_column(String(32), default="general", index=True)
    quality: Mapped[int] = mapped_column(Integer, default=5)  # экспертная 0-10
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DecisionCache(Base):
    """Кэш готовых решений. Вместо NULL в составе ключа - сентинел 'unknown'
    (NULL ломает UNIQUE-ограничение: NULL != NULL)."""

    __tablename__ = "decisions_cache"
    __table_args__ = (
        UniqueConstraint(
            "situation_hash", "domain", "decision_type", "eval_mode", "engine", "model",
            name="uq_cache_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    situation_hash: Mapped[str] = mapped_column(String(64), index=True)  # sha256(situation)
    situation: Mapped[str | None] = mapped_column(Text, nullable=True)  # текст ситуации (для чата/журнала)
    # беседа команды по этому решению (стандартный состав участников): один раз собрали -
    # отдаём мгновенно
    chat_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # беседа команды по этому решению (стандартный состав участников): один раз собрали -
    # отдаём мгновенно
    trace_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # трейс рассуждений агентов (NLP-2026)
    domain: Mapped[str] = mapped_column(String(32), default="unknown")
    decision_type: Mapped[str] = mapped_column(String(32), default="unknown")
    eval_mode: Mapped[str] = mapped_column(String(32), default="unknown")
    engine: Mapped[str] = mapped_column(String(16), default="unknown")
    model: Mapped[str] = mapped_column(String(64), default="unknown")
    decision: Mapped[str] = mapped_column(Text)
    critic_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class HitlQueue(Base):
    """Очередь Human-in-the-Loop: решения, ожидающие подтверждения продакт-владельца."""

    __tablename__ = "hitl_queue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    situation: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    domain: Mapped[str] = mapped_column(String(32), default="general")
    critic_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)  # текстовая обратная связь ревьюера
    reviewer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class EvaluationResult(Base):
    """Результаты оценки качества (NLP-2026, этап 13): одна ячейка
    (модель/режим, размер выборки) - метрики в JSON."""

    __tablename__ = "evaluation_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(64), default="qwen2.5:7b")
    mode: Mapped[str] = mapped_column(String(32), index=True)  # baseline | full | ...
    sample_size: Mapped[int] = mapped_column(Integer, index=True)  # 20 | 50 | 100
    metrics_json: Mapped[str] = mapped_column(Text)  # {"bleu": .., "chrf": .., ...}
    evaluation_time: Mapped[float] = mapped_column(Float, default=0.0)  # секунды
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ModelComparison(Base):
    """Сравнение режимов/моделей: winner - чей средний метрический ранг выше."""

    __tablename__ = "model_comparisons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    models_compared: Mapped[str] = mapped_column(Text)  # JSON-список "model:mode"
    sample_size: Mapped[int] = mapped_column(Integer)
    results_json: Mapped[str] = mapped_column(Text)  # метрики каждого участника
    winner: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )



class RoleRequest(Base):
    """Заявка пользователя на роль editor/admin.

    Пока заявку не подтвердили, человек остаётся user. Заявку на editor подтверждают
    editor и admin, заявку на admin - только admin; свою заявку подтверждать нельзя.
    """

    __tablename__ = "role_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    requested_role: Mapped[str] = mapped_column(String(16))  # "editor" | "admin"
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
