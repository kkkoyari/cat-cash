"""Конвейер обработки сообщения о деньгах (SPEC 8.3, 7.6, 7.7).

Общий для хендлеров (новое и отредактированное сообщение, reply на карточку) и задачи llm_retry.
"""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ReplyParameters
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards, texts
from catcash.config import Settings
from catcash.db.models import InboundMessage, Space, Transaction, User
from catcash.llm import parser
from catcash.llm.client import LLMClient, LLMError, LLMResponse
from catcash.llm.schemas import ParsedMessage
from catcash.repositories import categories as categories_repo
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import budgets, currency, records, timeutil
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
    return outcome, response, catalog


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
    now = datetime.now(UTC)
    existing = await transactions_repo.get_by_source(
        session, space.id, inbound.chat_id, inbound.message_id
    )
    fields: dict[str, Any] = {
        "model": response.model,
        "llm_response": _jsonable(response.data),
        "latency_ms": response.latency_ms,
    }

    if outcome.kind == "record":
        try:
            await _save_record(
                bot, session, space, inbound, author, outcome, catalog, existing, now
            )
        except currency.UnsupportedCurrencyError as exc:
            # курс пропал между проверкой и сохранением (или нет курса базовой валюты)
            await bot.send_message(
                inbound.chat_id,
                texts.unknown_currency(exc.currency),
                reply_parameters=_reply_to(inbound.message_id),
            )
            fields.update(status="unclear", result_kind="unclear")
        else:
            fields.update(status="parsed", result_kind="transaction")
    else:
        if existing is not None:  # исходное сообщение отредактировали, и записи в нём больше нет
            await records.soft_delete(session, space, existing, author.id, now)
            await _mark_card_deleted(bot, existing, author.first_name)
        replies = {"allocation": texts.ALLOCATIONS_LATER, "question": texts.QUESTIONS_LATER}
        reply = outcome.reply or replies[outcome.kind]
        await bot.send_message(
            inbound.chat_id, reply, reply_parameters=_reply_to(inbound.message_id)
        )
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
    existing: Transaction | None,
    now: datetime,
) -> None:
    """Создаёт запись или обновляет ту, что уже есть для этого исходного сообщения."""
    if existing is not None and existing.type == records.TX_TYPES[outcome.parsed.intent]:
        tx = await records.update_transaction(
            session, space, catalog, existing, outcome.parsed,
            editor_id=author.id, now=now, raw_text=inbound.text,
            fallback_currency=await records.default_currency(session, space, author.id),
        )  # fmt: skip
        await refresh_card(bot, session, space, tx)
        return
    tx = await records.create_transaction(
        session, space, catalog, outcome.parsed,
        author_id=author.id, raw_text=inbound.text,
        message_sent_at=inbound.message_sent_at, source_chat_id=inbound.chat_id,
        source_message_id=inbound.message_id, inbound_message_id=inbound.id, now=now,
    )  # fmt: skip
    if existing is not None:  # тип записи сменился: старую удаляем, новую создаём
        await records.soft_delete(session, space, existing, author.id, now)
        await _mark_card_deleted(bot, existing, author.first_name)
    card = await bot.send_message(
        inbound.chat_id,
        await render_card(session, space, tx),
        reply_parameters=_reply_to(inbound.message_id),
        reply_markup=keyboards.transaction_card(tx.id),
    )
    await transactions_repo.update_fields(session, space.id, tx.id, bot_message_id=card.message_id)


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
    tx: Transaction,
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
    try:
        outcome, _ = await parser.parse_correction(
            deps.llm, deps.settings.gemini_model, ctx, records.snapshot(tx, catalog, space), text
        )
    except LLMError:
        await bot.send_message(chat_id, texts.CORRECTION_FAILED, reply_parameters=reply)
        return
    if outcome.kind in ("unclear", "multiple"):
        await bot.send_message(chat_id, outcome.reply or texts.UNCLEAR, reply_parameters=reply)
        return
    if outcome.kind != "record":
        await bot.send_message(chat_id, texts.TYPE_CHANGE, reply_parameters=reply)
        return
    try:
        tx = await records.update_transaction(
            session, space, catalog, tx, outcome.parsed,
            editor_id=editor.id, now=now, fallback_currency=tx.original_currency,
        )  # fmt: skip
    except records.RecordTypeChangeError:
        await bot.send_message(chat_id, texts.TYPE_CHANGE, reply_parameters=reply)
        return
    except currency.UnsupportedCurrencyError as exc:
        await bot.send_message(
            chat_id, texts.unknown_currency(exc.currency), reply_parameters=reply
        )
        return
    await refresh_card(bot, session, space, tx)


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
