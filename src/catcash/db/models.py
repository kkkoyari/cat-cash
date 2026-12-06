"""ORM-модели. Целевая схема — SPEC.md, раздел 6."""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy import (
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from catcash.db.base import Base

Money = Numeric(14, 2)
Rate = Numeric(18, 8)
Currency = CHAR(3)


def _id() -> Mapped[int]:
    return mapped_column(BigInteger, Identity(always=True), primary_key=True)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


LANGUAGE_CHECK = "language IN ('ru','en')"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(LANGUAGE_CHECK, name="language"),)

    id: Mapped[int] = _id()
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str | None] = mapped_column(Text)
    language_code: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    # Язык интерфейса (SPEC 16): ставится по language_code при первом контакте, дальше — /lang.
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("'ru'"))
    # Нижняя клавиатура (была в версии 62325ab, потом убрана) показана пользователю — на этом
    # языке; бот скроет её ReplyKeyboardRemove и обнулит отметку (SPEC 16). NULL — клавиатуры нет.
    menu_language: Mapped[str | None] = mapped_column(Text)
    # Циклическая ссылка users <-> spaces: FK создаётся отдельным шагом миграции.
    personal_space_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("spaces.id", use_alter=True)
    )
    created_at: Mapped[datetime] = _now()


class Space(Base):
    __tablename__ = "spaces"
    __table_args__ = (
        CheckConstraint("type IN ('personal','family')", name="type"),
        CheckConstraint("month_start_day BETWEEN 1 AND 28", name="month_start_day"),
        CheckConstraint("status IN ('active','archived')", name="status"),
        CheckConstraint("(type = 'personal') = (telegram_chat_id IS NULL)", name="chat_id_by_type"),
        CheckConstraint(LANGUAGE_CHECK, name="language"),
    )

    id: Mapped[int] = _id()
    type: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    telegram_chat_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    owner_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    base_currency: Mapped[str] = mapped_column(Currency, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    month_start_day: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=sql_text("1")
    )
    weekly_report_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("true")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("'active'"))
    # Рабочий топик группы с топиками (SPEC 14.2): message_thread_id, General — 1; NULL — не выбран.
    topic_id: Mapped[int | None] = mapped_column(BigInteger)
    # Язык чата спейса: сообщения бота, стартовые категории (SPEC 16). Личный — как у владельца.
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("'ru'"))
    # Последнее предложение включить категорию каталога (specs/v2 В9): не чаще раза в сутки.
    category_suggested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # «Не надо» под бюджетом по тратам (specs/v2 В12): не предлагать 30 дней.
    budget_suggest_declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Вечернее напоминание (specs/v2 В13), местное время; NULL — выключено.
    reminder_time: Mapped[time | None] = mapped_column(Time)
    created_at: Mapped[datetime] = _now()


class SpaceMember(Base):
    __tablename__ = "space_members"
    __table_args__ = (
        CheckConstraint("role IN ('owner','member')", name="role"),
        # PK начинается с space_id; поиск семей пользователя (/family) идёт по user_id
        Index("ix_space_members_user_id", "user_id"),
    )

    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    input_currency: Mapped[str | None] = mapped_column(Currency)
    joined_at: Mapped[datetime] = _now()
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (CheckConstraint("kind IN ('expense','income','savings')", name="kind"),)

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    # Этап 6: категории доходов. is_default — «Другое» у расходных, «Прочие доходы» у доходных.
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("'expense'"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    emoji: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("''"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql_text("0"))
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    # Ключ стартовой категории (groceries, salary, …): по нему название переводится при смене
    # языка (SPEC 16). NULL — категория пользователя или переименованная стартовая.
    default_key: Mapped[str | None] = mapped_column(Text)
    # Категория каталога (specs/v2 В9): «Не надо» под предложением включить — больше не предлагать.
    suggest_declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "uq_categories_space_id_lower_name",
    Category.space_id,
    func.lower(Category.name),
    unique=True,
)


class InboundMessage(Base):
    __tablename__ = "inbound_messages"
    __table_args__ = (
        CheckConstraint("input_kind IN ('text','voice')", name="input_kind"),
        CheckConstraint("status IN ('pending','parsed','unclear','failed')", name="status"),
        CheckConstraint(
            "result_kind IN "
            "('transaction','allocation','question','set_balance','unclear','multiple')",
            name="result_kind",
        ),
        UniqueConstraint("chat_id", "message_id"),
        # llm_retry: очередь pending без просмотра всей истории сообщений
        Index(
            "ix_inbound_messages_id_pending",
            "id",
            postgresql_where=sql_text("status = 'pending'"),
        ),
        # ответ reply-ем на переспрос: какое сообщение переспрашивали
        Index(
            "ix_inbound_messages_chat_id_clarification_message_id",
            "chat_id",
            "clarification_message_id",
            postgresql_where=sql_text("clarification_message_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    input_kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_text("'text'"))
    message_sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    result_kind: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql_text("0"))
    model: Mapped[str | None] = mapped_column(Text)
    llm_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    # Этап 6: file_id голосового — чтобы доразобрать его задачей llm_retry.
    voice_file_id: Mapped[str | None] = mapped_column(Text)
    # Сообщение бота «⏳ Записываю…»: в него редактируется результат разбора (specs/v2.md, В1);
    # пока сообщение в pending — это «Разбор задерживается…». После ответа — null.
    reply_message_id: Mapped[int | None] = mapped_column(BigInteger)
    # Переспрос бота на это сообщение (текст и id): ответ на него разбирается с контекстом (8.3).
    clarification: Mapped[str | None] = mapped_column(Text)
    clarification_message_id: Mapped[int | None] = mapped_column(BigInteger)
    # Это сообщение — ответ на переспрос к сообщению answers_inbound_id.
    answers_inbound_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("inbound_messages.id")
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("type IN ('EXPENSE','INCOME','SAVING','DEBT','ADJUSTMENT')", name="type"),
        CheckConstraint("direction IN ('in','out')", name="direction"),
        CheckConstraint(
            "(type IN ('EXPENSE','INCOME')) = (direction IS NULL)", name="direction_by_type"
        ),
        CheckConstraint(
            "(type IN ('DEBT','ADJUSTMENT')) = (category_id IS NULL)", name="category_by_type"
        ),
        CheckConstraint(
            "(type = 'DEBT') = (counterparty IS NOT NULL)", name="counterparty_by_type"
        ),
        CheckConstraint("original_amount > 0", name="original_amount_positive"),
        CheckConstraint("exchange_rate > 0", name="exchange_rate_positive"),
        Index(
            "ix_transactions_space_id_spent_at",
            "space_id",
            "spent_at",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        Index(
            "ix_transactions_space_id_category_id_spent_at",
            "space_id",
            "category_id",
            "spent_at",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        # записи из одного сообщения — на каждом сообщении, правке и доразборе (pipeline)
        Index(
            "ix_transactions_source_chat_id_source_message_id",
            "source_chat_id",
            "source_message_id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        # карточка по ответу на неё (исправление реплаем)
        Index(
            "ix_transactions_source_chat_id_bot_message_id",
            "source_chat_id",
            "bot_message_id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        # /last: последние записи по времени создания (обратный проход индекса)
        Index(
            "ix_transactions_space_id_created_at",
            "space_id",
            "created_at",
            "id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    inbound_message_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("inbound_messages.id")
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    # Знак для баланса у SAVING, DEBT, ADJUSTMENT: in — деньги пришли, out — ушли (specs/v2 В4).
    direction: Mapped[str | None] = mapped_column(Text)
    # Категория: у расходов, доходов и накоплений (фонд); у долгов и корректировок её нет.
    category_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("categories.id"))
    counterparty: Mapped[str | None] = mapped_column(Text)  # с кем долг (DEBT)
    original_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    original_currency: Mapped[str] = mapped_column(Currency, nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    base_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    rate_date: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    spent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    message_sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    updated_by_user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    source_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    source_message_id: Mapped[int | None] = mapped_column(BigInteger)
    bot_message_id: Mapped[int | None] = mapped_column(BigInteger)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetDefault(Base):
    __tablename__ = "budget_defaults"
    __table_args__ = (CheckConstraint("amount >= 0", name="amount_non_negative"),)

    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), primary_key=True)
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), primary_key=True
    )
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    updated_at: Mapped[datetime] = _now()


class BudgetPeriod(Base):
    __tablename__ = "budget_periods"
    __table_args__ = (
        CheckConstraint("status IN ('open','closed')", name="status"),
        UniqueConstraint("space_id", "period_start"),
        Index(
            "uq_budget_periods_space_id_open",
            "space_id",
            unique=True,
            postgresql_where=sql_text("status = 'open'"),
        ),
    )

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    # Только для итогового сообщения; источник истины — формулы SPEC 6.1.
    leftover_snapshot: Mapped[Decimal | None] = mapped_column(Money)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetLimit(Base):
    __tablename__ = "budget_limits"
    __table_args__ = (CheckConstraint("amount >= 0", name="amount_non_negative"),)

    budget_period_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("budget_periods.id"), primary_key=True
    )
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), primary_key=True
    )
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)


class BudgetAllocation(Base):
    __tablename__ = "budget_allocations"
    __table_args__ = (
        CheckConstraint("original_amount > 0", name="original_amount_positive"),
        # те же поиски, что у transactions: по исходному сообщению и по карточке
        Index(
            "ix_budget_allocations_source_chat_id_source_message_id",
            "source_chat_id",
            "source_message_id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        Index(
            "ix_budget_allocations_source_chat_id_bot_message_id",
            "source_chat_id",
            "bot_message_id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        # добавки периода: статус бюджета, алерты, сверхостаток (SPEC 6.1)
        Index(
            "ix_budget_allocations_budget_period_id",
            "budget_period_id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        # /last и сумма всех добавок спейса
        Index(
            "ix_budget_allocations_space_id_created_at",
            "space_id",
            "created_at",
            "id",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    budget_period_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("budget_periods.id"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    inbound_message_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("inbound_messages.id")
    )
    original_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    original_currency: Mapped[str] = mapped_column(Currency, nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    base_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    source_message_id: Mapped[int | None] = mapped_column(BigInteger)
    bot_message_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _now()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AlertRule(Base):
    __tablename__ = "alert_rules"
    __table_args__ = (
        CheckConstraint("threshold_pct BETWEEN 1 AND 200", name="threshold_pct"),
        UniqueConstraint("space_id", "threshold_pct"),
    )

    id: Mapped[int] = _id()
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    threshold_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class AlertEvent(Base):
    __tablename__ = "alert_events"

    budget_period_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("budget_periods.id"), primary_key=True
    )
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), primary_key=True
    )
    threshold_pct: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    sent_at: Mapped[datetime] = _now()


class CurrencyRate(Base):
    __tablename__ = "currency_rates"

    base: Mapped[str] = mapped_column(Currency, primary_key=True)  # всегда 'USD'
    quote: Mapped[str] = mapped_column(Currency, primary_key=True)
    rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)  # 1 USD = rate quote
    rate_date: Mapped[date] = mapped_column(Date, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at: Mapped[datetime] = _now()


class JobRun(Base):
    __tablename__ = "job_runs"

    job: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    done_at: Mapped[datetime] = _now()


class PendingInput(Base):
    """Ожидание текстового ввода (онбординг, /settings) вместо FSM в памяти."""

    __tablename__ = "pending_inputs"

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmCall(Base):
    """Телеметрия LLM-роутера (specs/llm-fallback.md, 7.2): без текста, сумм и ответа модели."""

    __tablename__ = "llm_calls"
    __table_args__ = (Index("ix_llm_calls_created_at", "created_at"),)

    id: Mapped[int] = _id()
    created_at: Mapped[datetime] = _now()
    call_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    tier: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    repair: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql_text("false"))
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(Text)
    agreement: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Event(Base):
    """Продуктовая аналитика (specs/v2.md, В16): без текста сообщений, сумм и имён."""

    __tablename__ = "events"
    __table_args__ = (Index("ix_events_name_occurred_at", "name", "occurred_at"),)

    id: Mapped[int] = _id()
    occurred_at: Mapped[datetime] = _now()
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    space_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("spaces.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    props: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )


class SpaceHint(Base):
    """Память спейса (specs/v2.md В8): заметка → тип и категория, как их поправил человек."""

    __tablename__ = "space_hints"

    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)  # нормализованная заметка
    type: Mapped[str] = mapped_column(Text, nullable=False)  # EXPENSE / INCOME / SAVING / DEBT
    category_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("categories.id"))
    hits: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql_text("1"))
    updated_at: Mapped[datetime] = _now()


class CurrencyAlias(Base):
    """«рубли» в этом спейсе = BYN (specs/v2.md В8): что вернула модель → что выбрал человек."""

    __tablename__ = "currency_aliases"

    space_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("spaces.id"), primary_key=True)
    from_code: Mapped[str] = mapped_column(Currency, primary_key=True)
    to_code: Mapped[str] = mapped_column(Currency, nullable=False)
    updated_at: Mapped[datetime] = _now()
