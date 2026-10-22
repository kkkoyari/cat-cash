"""Конвейер обработки сообщения о деньгах (SPEC 8.3, 7.6, 7.7).

Общий для хендлеров (новое и отредактированное сообщение, reply на карточку) и задачи llm_retry.
"""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ReplyParameters
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards, texts
from catcash.config import Settings
from catcash.db.models import BudgetAllocation, InboundMessage, Space, Transaction, User
from catcash.llm import parser
from catcash.llm.client import LLMClient, LLMError, LLMResponse
from catcash.llm.schemas import ParsedMessage, Query
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import alerts, budgets, currency, records, reports, timeutil
from catcash.services.records import Catalog

log = logging.getLogger(__name__)

ParseResult = tuple[parser.Outcome, LLMResponse[ParsedMessage], Catalog]


@dataclass(frozen=True)
class Deps:
    llm: LLMClient
    settings: Settings


def _jsonable(data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(
        json.dumps(data, default=lambda o: float(o) if isinstance(o, Decimal) else str(o))
    )


def _reply_to(message_id: int) -> ReplyParameters:
    return ReplyParameters(message_id=message_id, allow_sending_without_reply=True)


async def render_card(session: AsyncSession, space: Space, tx: Transaction) -> str:
    author = await users_repo.get(session, tx.user_id)
    editor = await users_repo.get(session, tx.updated_by_user_id) if tx.updated_by_user_id else None
    category = (
        await categories_repo.get(session, space.id, tx.category_id) if tx.category_id else None
    )
    extra = await budgets.extra_balance(session, space.id) if tx.type == "INCOME" else None
    return formatting.transaction_card(
        tx,
        category=category,
        author=author.first_name if author else "?",
        base_currency=space.base_currency,
        local_day=timeutil.local_date(tx.spent_at, space.timezone),
        today=timeutil.local_date(datetime.now(UTC), space.timezone),
        extra_balance=extra,
        editor=editor.first_name if editor else None,
    )


async def refresh_card(bot: Bot, session: AsyncSession, space: Space, tx: Transaction) -> None:
    if tx.source_chat_id is None or tx.bot_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=await render_card(session, space, tx),
            chat_id=tx.source_chat_id,
            message_id=tx.bot_message_id,
            reply_markup=keyboards.transaction_card(tx.id),
        )
    except TelegramAPIError as exc:  # «message is not modified», карточку удалили и т.п.
        log.info("card not refreshed", extra={"tx_id": tx.id, "error": type(exc).__name__})


async def _mark_card_deleted(bot: Bot, tx: Transaction, name: str) -> None:
    if tx.source_chat_id is None or tx.bot_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=formatting.deleted_card(name),
            chat_id=tx.source_chat_id,
            message_id=tx.bot_message_id,
        )
    except TelegramAPIError:
        pass


async def run_parse(
    session: AsyncSession, deps: Deps, space: Space, text: str, sent_at: datetime
) -> ParseResult | None:
    """None — оба вызова LLM не удались, сообщение уходит в pending."""
    catalog = await records.load_catalog(session, space)
    ctx = await records.parse_context(session, space, catalog, sent_at)
    try:
        outcome, response = await parser.parse_message(
            deps.llm, deps.settings.gemini_model, ctx, text
        )
    except LLMError:
        return None
    if outcome.kind == "question" and not reports.query_is_valid(outcome.parsed.query):
        # SPEC 8.3 п. 4: невалидный query — повторно, моделью для вопросов
        try:
            retry, retry_response = await parser.parse_message(
                deps.llm, deps.settings.gemini_model_questions, ctx, text
            )
        except LLMError:
            retry = None
        if retry is not None and reports.query_is_valid(retry.parsed.query):
            outcome, response = retry, retry_response
        else:
            outcome = parser.Outcome("unclear", outcome.parsed, texts.QUESTION_UNCLEAR)
    return outcome, response, catalog


@dataclass
class Existing:
    """Записи, уже созданные из этого исходного сообщения (повтор, правка, доразбор)."""

    tx: Transaction | None
    allocation: BudgetAllocation | None


async def _existing(session: AsyncSession, space: Space, inbound: InboundMessage) -> Existing:
    return Existing(
        await transactions_repo.get_by_source(
            session, space.id, inbound.chat_id, inbound.message_id
        ),
        await budgets_repo.get_allocation_by_source(
            session, space.id, inbound.chat_id, inbound.message_id
        ),
    )


async def _drop_tx(bot: Bot, session: AsyncSession, space: Space, tx: Transaction, user: User):
    await records.soft_delete(session, space, tx, user.id, datetime.now(UTC))
    await _mark_card_deleted(bot, tx, user.first_name)


async def _drop_allocation(
    bot: Bot, session: AsyncSession, space: Space, allocation: BudgetAllocation, user: User
) -> None:
    await records.delete_allocation(session, space, allocation, datetime.now(UTC))
    await _edit_quietly(
        bot, allocation.source_chat_id, allocation.bot_message_id,
        formatting.allocation_deleted(user.first_name),
    )  # fmt: skip
    await notify_alert(bot, session, space, allocation.source_chat_id, allocation.category_id,
                       datetime.now(UTC))  # fmt: skip


async def deliver(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    result: ParseResult,
) -> None:
    """Сохраняет запись или переспрашивает; обновляет inbound_messages."""
    outcome, response, catalog = result
    existing = await _existing(session, space, inbound)
    fields: dict[str, Any] = {
        "model": response.model,
        "llm_response": _jsonable(response.data),
        "latency_ms": response.latency_ms,
    }
    reply = _reply_to(inbound.message_id)

    if outcome.kind in ("record", "allocation"):
        try:
            if outcome.kind == "record":
                await _save_record(bot, session, space, inbound, author, outcome, catalog, existing)
                fields.update(status="parsed", result_kind="transaction")
            else:
                await _save_allocation(
                    bot, session, space, inbound, author, outcome, catalog, existing
                )
                fields.update(status="parsed", result_kind="allocation")
        except currency.UnsupportedCurrencyError as exc:
            # нет курса базовой валюты или курс пропал между проверкой и сохранением
            await bot.send_message(
                inbound.chat_id, texts.unknown_currency(exc.currency), reply_parameters=reply
            )
            fields.update(status="unclear", result_kind="unclear")
    else:
        # исходное сообщение отредактировали, и записи в нём больше нет
        if existing.tx is not None:
            await _drop_tx(bot, session, space, existing.tx, author)
        if existing.allocation is not None:
            await _drop_allocation(bot, session, space, existing.allocation, author)
        if outcome.kind == "question":
            assert outcome.parsed.query is not None
            text = await answer_text(
                session, space, outcome.parsed.query,
                timeutil.local_date(inbound.message_sent_at, space.timezone),
            )  # fmt: skip
        else:
            text = outcome.reply or texts.UNCLEAR
        await bot.send_message(inbound.chat_id, text, reply_parameters=reply)
        if outcome.kind in ("unclear", "multiple"):
            fields.update(status="unclear", result_kind=outcome.kind)
        else:
            fields.update(status="parsed", result_kind=outcome.kind)

    await inbound_repo.update_fields(session, space.id, inbound.id, **fields)
    log.info(
        "message parsed",
        extra={
            "inbound_id": inbound.id,
            "intent": outcome.parsed.intent,
            "kind": outcome.kind,
            "latency_ms": response.latency_ms,
        },
    )


async def _save_record(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    outcome: parser.Outcome,
    catalog: Catalog,
    existing: Existing,
) -> None:
    """Создаёт расход/доход или обновляет тот, что уже есть для этого исходного сообщения."""
    now = datetime.now(UTC)
    if existing.allocation is not None:
        await _drop_allocation(bot, session, space, existing.allocation, author)
    old = existing.tx
    if old is not None and old.type == records.TX_TYPES[outcome.parsed.intent]:
        tx = await records.update_transaction(
            session, space, catalog, old, outcome.parsed,
            editor_id=author.id, now=now, raw_text=inbound.text,
            fallback_currency=await records.default_currency(session, space, author.id),
        )  # fmt: skip
        await refresh_card(bot, session, space, tx)
    else:
        tx = await records.create_transaction(
            session, space, catalog, outcome.parsed,
            author_id=author.id, raw_text=inbound.text,
            message_sent_at=inbound.message_sent_at, source_chat_id=inbound.chat_id,
            source_message_id=inbound.message_id, inbound_message_id=inbound.id, now=now,
        )  # fmt: skip
        if old is not None:  # тип записи сменился: старую удаляем, новую создаём
            await _drop_tx(bot, session, space, old, author)
        card = await bot.send_message(
            inbound.chat_id,
            await render_card(session, space, tx),
            reply_parameters=_reply_to(inbound.message_id),
            reply_markup=keyboards.transaction_card(tx.id),
        )
        await transactions_repo.update_fields(
            session, space.id, tx.id, bot_message_id=card.message_id
        )
    if tx.category_id is not None:
        await notify_alert(bot, session, space, inbound.chat_id, tx.category_id, tx.spent_at)


async def _save_allocation(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    outcome: parser.Outcome,
    catalog: Catalog,
    existing: Existing,
) -> None:
    """«+2000 продукты»: добавка в текущий период из экстра-баланса (SPEC 8.5)."""
    if existing.tx is not None:
        await _drop_tx(bot, session, space, existing.tx, author)
    if existing.allocation is not None:
        allocation = await records.update_allocation(
            session, space, catalog, existing.allocation, outcome.parsed,
            raw_text=inbound.text,
            fallback_currency=await records.default_currency(session, space, author.id),
        )  # fmt: skip
        await refresh_allocation_card(bot, session, space, allocation)
        return
    allocation = await records.create_allocation(
        session, space, catalog, outcome.parsed,
        author_id=author.id, raw_text=inbound.text, source_chat_id=inbound.chat_id,
        source_message_id=inbound.message_id, inbound_message_id=inbound.id,
        now=datetime.now(UTC),
    )  # fmt: skip
    card = await bot.send_message(
        inbound.chat_id,
        await render_allocation_card(session, space, allocation),
        reply_parameters=_reply_to(inbound.message_id),
        reply_markup=keyboards.allocation_card(allocation.id),
    )
    await budgets_repo.update_allocation(
        session, space.id, allocation.id, bot_message_id=card.message_id
    )


async def budget_text(session: AsyncSession, space: Space) -> str:
    """/budget: бюджет открытого периода по категориям и экстра-баланс (SPEC 8.9)."""
    period = await budgets.ensure_open_period(session, space, datetime.now(UTC))
    summary = await budgets.period_summary(session, space, period)
    return formatting.budget_report(
        summary,
        tz=space.timezone,
        base_currency=space.base_currency,
        extra_balance=await budgets.extra_balance(session, space.id),
    )


async def answer_text(session: AsyncSession, space: Space, query: Query, today: date) -> str:
    """Вопрос свободным текстом → один из заранее написанных запросов (SPEC 8.8)."""
    answer = await reports.answer_query(session, space, query, today)
    authors = {u.id: u.first_name for u in await spaces_repo.list_active_members(session, space.id)}
    for tx in answer.rows:
        if tx.user_id not in authors:
            user = await users_repo.get(session, tx.user_id)
            authors[tx.user_id] = user.first_name if user else "?"
    categories = {c.id: c for c in await categories_repo.list_all(session, space.id)}
    return formatting.query_answer(
        answer,
        base_currency=space.base_currency,
        today=today,
        tz=space.timezone,
        authors=authors,
        categories=categories,
    )


async def render_allocation_card(
    session: AsyncSession, space: Space, allocation: BudgetAllocation
) -> str:
    author = await users_repo.get(session, allocation.user_id)
    category = await categories_repo.get(session, space.id, allocation.category_id)
    period = await budgets_repo.get_period(session, space.id, allocation.budget_period_id)
    assert period is not None
    category_budget, _ = await budgets.category_status(
        session, space, period, allocation.category_id
    )
    return formatting.allocation_card(
        allocation,
        category=category,
        author=author.first_name if author else "?",
        base_currency=space.base_currency,
        month=formatting.period_month(period, space.timezone),
        category_budget=category_budget,
        extra_balance=await budgets.extra_balance(session, space.id),
    )


async def refresh_allocation_card(
    bot: Bot, session: AsyncSession, space: Space, allocation: BudgetAllocation
) -> None:
    await _edit_quietly(
        bot,
        allocation.source_chat_id,
        allocation.bot_message_id,
        await render_allocation_card(session, space, allocation),
        keyboards.allocation_card(allocation.id),
    )


async def _edit_quietly(
    bot: Bot, chat_id: int | None, message_id: int | None, text: str, markup: Any = None
) -> None:
    if chat_id is None or message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup
        )
    except TelegramAPIError as exc:  # «message is not modified», карточку удалили и т.п.
        log.info("card not edited", extra={"message_id": message_id, "error": type(exc).__name__})


async def notify_alert(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    chat_id: int | None,
    category_id: int,
    moment: datetime,
) -> None:
    """Алерт 80/100 % по категории (SPEC 8.7) — в чат спейса, один раз за период."""
    alert = await alerts.check(session, space, category_id, moment)
    if alert is None or chat_id is None:
        return
    await bot.send_message(
        chat_id,
        formatting.alert(
            category=alert.category,
            threshold=alert.threshold,
            budget=alert.budget,
            spent=alert.spent,
            pct=alert.pct,
            suggestion=alert.suggestion,
            extra_balance=alert.extra_balance,
            base_currency=space.base_currency,
        ),
    )


async def process_inbound(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    inbound: InboundMessage,
) -> None:
    result = await run_parse(session, deps, space, inbound.text, inbound.message_sent_at)
    if result is None:
        wait = await bot.send_message(
            inbound.chat_id, texts.WAIT, reply_parameters=_reply_to(inbound.message_id)
        )
        await inbound_repo.update_fields(
            session, space.id, inbound.id,
            status="pending", attempts=1, wait_message_id=wait.message_id,
        )  # fmt: skip
        log.warning("message pending", extra={"inbound_id": inbound.id})
        return
    await deliver(bot, session, space, inbound, author, result)


async def handle_message(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    *,
    chat_id: int,
    message_id: int,
    text: str,
    sent_at: datetime,
) -> None:
    if len(text) > parser.MAX_TEXT_LENGTH:
        await bot.send_message(chat_id, texts.TOO_LONG, reply_parameters=_reply_to(message_id))
        return
    inbound = await inbound_repo.insert_new(
        session,
        space_id=space.id,
        user_id=author.id,
        chat_id=chat_id,
        message_id=message_id,
        text=text,
        message_sent_at=sent_at,
    )
    if inbound is None:  # повторная доставка апдейта
        return
    await process_inbound(bot, session, deps, space, author, inbound)


async def handle_edited(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    *,
    chat_id: int,
    message_id: int,
    text: str,
    sent_at: datetime,
) -> None:
    """Исходное сообщение отредактировали: переразбираем текст целиком (SPEC 8.6)."""
    inbound = await inbound_repo.get_by_message(session, space.id, chat_id, message_id)
    if inbound is None:
        await handle_message(
            bot, session, deps, space, author,
            chat_id=chat_id, message_id=message_id, text=text, sent_at=sent_at,
        )  # fmt: skip
        return
    if len(text) > parser.MAX_TEXT_LENGTH:
        await bot.send_message(chat_id, texts.TOO_LONG, reply_parameters=_reply_to(message_id))
        return
    await inbound_repo.update_fields(
        session, space.id, inbound.id, text=text, status="pending", attempts=0
    )
    await session.refresh(inbound)
    await process_inbound(bot, session, deps, space, author, inbound)


async def handle_correction(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    editor: User,
    record: Transaction | BudgetAllocation,
    *,
    chat_id: int,
    message_id: int,
    text: str,
) -> None:
    """Reply на карточку: «не 1200, а 1100», «это было 13 октября», «это в кафе» (SPEC 7.6)."""
    now = datetime.now(UTC)
    catalog = await records.load_catalog(session, space)
    ctx = await records.parse_context(session, space, catalog, now)
    reply = _reply_to(message_id)
    is_allocation = isinstance(record, BudgetAllocation)
    snapshot = (
        records.allocation_snapshot(record, catalog)
        if isinstance(record, BudgetAllocation)
        else records.snapshot(record, catalog, space)
    )
    try:
        outcome, _ = await parser.parse_correction(
            deps.llm, deps.settings.gemini_model, ctx, snapshot, text
        )
    except LLMError:
        await bot.send_message(chat_id, texts.CORRECTION_FAILED, reply_parameters=reply)
        return
    if outcome.kind in ("unclear", "multiple"):
        await bot.send_message(chat_id, outcome.reply or texts.UNCLEAR, reply_parameters=reply)
        return
    if outcome.kind != ("allocation" if is_allocation else "record"):
        await bot.send_message(chat_id, texts.TYPE_CHANGE, reply_parameters=reply)
        return
    try:
        if isinstance(record, BudgetAllocation):
            allocation = await records.update_allocation(
                session, space, catalog, record, outcome.parsed,
                fallback_currency=record.original_currency.strip(),
            )  # fmt: skip
        else:
            tx = await records.update_transaction(
                session, space, catalog, record, outcome.parsed,
                editor_id=editor.id, now=now, fallback_currency=record.original_currency,
            )  # fmt: skip
    except records.RecordTypeChangeError:
        await bot.send_message(chat_id, texts.TYPE_CHANGE, reply_parameters=reply)
        return
    except currency.UnsupportedCurrencyError as exc:
        await bot.send_message(
            chat_id, texts.unknown_currency(exc.currency), reply_parameters=reply
        )
        return
    if isinstance(record, BudgetAllocation):
        await refresh_allocation_card(bot, session, space, allocation)
        return
    await refresh_card(bot, session, space, tx)
    if tx.category_id is not None:
        await notify_alert(bot, session, space, chat_id, tx.category_id, tx.spent_at)


async def retry_inbound(
    bot: Bot, session: AsyncSession, deps: Deps, inbound: InboundMessage
) -> None:
    """Доразбор pending-сообщения задачей llm_retry (SPEC 7.7)."""
    space = await spaces_repo.get(session, inbound.space_id)
    author = await users_repo.get(session, inbound.user_id)
    if space is None or author is None or space.status != "active":
        await inbound_repo.update_fields(session, inbound.space_id, inbound.id, status="failed")
        return
    attempts = inbound.attempts + 1
    result = await run_parse(session, deps, space, inbound.text, inbound.message_sent_at)
    if result is None:
        if attempts < deps.settings.llm_retry_max_attempts:
            await inbound_repo.update_fields(session, space.id, inbound.id, attempts=attempts)
            return
        await inbound_repo.update_fields(
            session, space.id, inbound.id, attempts=attempts, status="failed"
        )
        try:
            if inbound.wait_message_id is not None:
                await bot.edit_message_text(
                    text=texts.PARSE_FAILED,
                    chat_id=inbound.chat_id,
                    message_id=inbound.wait_message_id,
                )
            else:
                await bot.send_message(
                    inbound.chat_id,
                    texts.PARSE_FAILED,
                    reply_parameters=_reply_to(inbound.message_id),
                )
        except TelegramAPIError:
            pass
        log.warning("message failed", extra={"inbound_id": inbound.id, "attempts": attempts})
        return
    await inbound_repo.update_fields(session, space.id, inbound.id, attempts=attempts)
    await deliver(bot, session, space, inbound, author, result)
    if inbound.wait_message_id is not None:
        try:
            await bot.delete_message(inbound.chat_id, inbound.wait_message_id)
        except TelegramAPIError:
            pass
