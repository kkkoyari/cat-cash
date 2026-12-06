"""Точки входа конвейера: новое, голосовое, отредактированное сообщение, reply-правка карточки
и доразбор задачей llm_retry (SPEC 8.3, 7.6, 7.7)."""

import logging
from datetime import UTC, datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import cards, sending
from catcash.bot.alerts import notify_alert
from catcash.bot.pipeline.deliver import deliver
from catcash.bot.pipeline.deps import Deps, allowed
from catcash.bot.pipeline.parse import answered, parse_inbound
from catcash.bot.sending import texts
from catcash.db.models import BudgetAllocation, InboundMessage, Space, Transaction, User
from catcash.llm import parser
from catcash.llm.client import Audio, LLMError
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import currency, hints, records

log = logging.getLogger(__name__)

MAX_VOICE_SECONDS = 60


async def _record_of_answers(
    session: AsyncSession, space: Space, asked: InboundMessage
) -> Transaction | None:
    """Единственная живая запись, созданная прежним ответом на этот переспрос."""
    for answer in reversed(await inbound_repo.answers_of(session, space.id, asked.id)):
        txs = await transactions_repo.list_by_source(
            session, space.id, answer.chat_id, answer.message_id
        )
        if len(txs) == 1:
            return txs[0]
    return None


async def _progress(bot: Bot, session: AsyncSession, space: Space, inbound: InboundMessage) -> None:
    """Сразу ответить «Записываю…»: результат потом придёт правкой этого сообщения (В1)."""
    t = texts(space)
    sent = await sending.send(
        bot, space, inbound.chat_id,
        t.PROGRESS_VOICE if inbound.input_kind == "voice" else t.PROGRESS,
        reply_parameters=sending.reply_to(inbound.message_id),
    )  # fmt: skip
    await inbound_repo.update_fields(
        session, space.id, inbound.id, reply_message_id=sent.message_id
    )
    inbound.reply_message_id = sent.message_id


async def process_inbound(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    inbound: InboundMessage,
) -> None:
    result = await parse_inbound(bot, session, deps, space, inbound)
    if result is None:
        # «Записываю…» → «Разбор задерживается…»; llm_retry потом отредактирует его в карточку
        if inbound.reply_message_id is not None:
            wait_id = inbound.reply_message_id
            await cards.edit_quietly(bot, inbound.chat_id, wait_id, texts(space).WAIT)
        else:
            wait = await sending.send(
                bot, space, inbound.chat_id, texts(space).WAIT,
                reply_parameters=sending.reply_to(inbound.message_id),
            )  # fmt: skip
            wait_id = wait.message_id
        await inbound_repo.update_fields(
            session, space.id, inbound.id,
            status="pending", attempts=1, reply_message_id=wait_id,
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
    reply_to_message_id: int | None = None,
) -> None:
    if len(text) > parser.MAX_TEXT_LENGTH:
        await sending.send(
            bot, space, chat_id, texts(space).TOO_LONG,
            reply_parameters=sending.reply_to(message_id),
        )  # fmt: skip
        return
    if not await allowed(bot, deps, space, author, chat_id, message_id):
        return
    if await inbound_repo.get_by_message(session, space.id, chat_id, message_id) is not None:
        return  # повторная доставка апдейта или повторное нажатие кнопки-ответа
    asked = await answered(session, space, author, chat_id, reply_to_message_id, sent_at)
    if asked is not None and reply_to_message_id is not None:
        # на этот переспрос уже ответили и запись есть — новый ответ её правит (specs/v2 В10)
        record = await _record_of_answers(session, space, asked)
        if record is not None:
            await handle_correction(
                bot, session, deps, space, author, record,
                chat_id=chat_id, message_id=message_id, text=text,
            )  # fmt: skip
            return
    inbound = await inbound_repo.insert_new(
        session,
        space_id=space.id,
        user_id=author.id,
        chat_id=chat_id,
        message_id=message_id,
        text=text,
        message_sent_at=sent_at,
        answers_inbound_id=asked.id if asked else None,
    )
    if inbound is None:  # повторная доставка апдейта
        return
    await _progress(bot, session, space, inbound)
    await process_inbound(bot, session, deps, space, author, inbound)


async def handle_voice(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    *,
    chat_id: int,
    message_id: int,
    file_id: str,
    duration: int,
    sent_at: datetime,
    reply_to_message_id: int | None = None,
) -> None:
    """Голосовое до минуты — в Gemini тем же запросом (SPEC 14.1)."""
    if duration > MAX_VOICE_SECONDS:
        await sending.send(
            bot, space, chat_id, texts(space).VOICE_TOO_LONG,
            reply_parameters=sending.reply_to(message_id),
        )  # fmt: skip
        return
    if not await allowed(bot, deps, space, author, chat_id, message_id):
        return
    asked = await answered(session, space, author, chat_id, reply_to_message_id, sent_at)
    inbound = await inbound_repo.insert_new(
        session,
        space_id=space.id,
        user_id=author.id,
        chat_id=chat_id,
        message_id=message_id,
        text=texts(space).VOICE_PLACEHOLDER,
        message_sent_at=sent_at,
        input_kind="voice",
        voice_file_id=file_id,
        answers_inbound_id=asked.id if asked else None,
    )
    if inbound is None:  # повторная доставка апдейта
        return
    await _progress(bot, session, space, inbound)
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
        await sending.send(
            bot, space, chat_id, texts(space).TOO_LONG,
            reply_parameters=sending.reply_to(message_id),
        )  # fmt: skip
        return
    if not await allowed(bot, deps, space, author, chat_id, message_id):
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
    voice_file_id: str | None = None,
    duration: int = 0,
) -> None:
    """Reply на карточку: «не 1200, а 1100», «это было 13 октября», «это в кафе» (SPEC 7.6).

    Голосовой reply (voice_file_id) — расшифровка и правка одним запросом (specs/v2 В7).
    """
    t = texts(space)
    if voice_file_id is not None and duration > MAX_VOICE_SECONDS:
        reply = sending.reply_to(message_id)
        await sending.send(bot, space, chat_id, t.VOICE_TOO_LONG, reply_parameters=reply)
        return
    if not await allowed(bot, deps, space, editor, chat_id, message_id):
        return
    if isinstance(record, Transaction) and record.type == "ADJUSTMENT":
        reply = sending.reply_to(message_id)
        await sending.send(bot, space, chat_id, t.ADJUSTMENT_NO_EDIT, reply_parameters=reply)
        return
    now = datetime.now(UTC)
    catalog = await records.load_catalog(session, space)
    ctx = await records.parse_context(session, space, catalog, now)
    reply = sending.reply_to(message_id)
    is_allocation = isinstance(record, BudgetAllocation)
    snapshot = (
        records.allocation_snapshot(record, catalog)
        if isinstance(record, BudgetAllocation)
        else records.snapshot(record, catalog, space)
    )
    category_before = record.category_id
    currency_before = record.original_currency
    try:
        if voice_file_id is not None:
            audio = await _download(bot, voice_file_id)
            outcome, _ = await parser.parse_voice_correction(deps.llm, ctx, snapshot, audio)
        else:
            outcome, _ = await parser.parse_correction(deps.llm, ctx, snapshot, text)
    except (LLMError, TelegramAPIError):
        await sending.send(bot, space, chat_id, t.CORRECTION_FAILED, reply_parameters=reply)
        return
    if outcome.kind in ("unclear", "multiple"):
        await sending.send(bot, space, chat_id, outcome.reply or t.UNCLEAR, reply_parameters=reply)
        return
    if outcome.kind != ("allocation" if is_allocation else "record"):
        await sending.send(bot, space, chat_id, t.TYPE_CHANGE, reply_parameters=reply)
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
        await sending.send(bot, space, chat_id, t.TYPE_CHANGE, reply_parameters=reply)
        return
    except currency.UnsupportedCurrencyError as exc:
        await sending.send(
            bot, space, chat_id, t.unknown_currency(exc.currency), reply_parameters=reply
        )
        return
    if isinstance(record, BudgetAllocation):
        await cards.refresh_allocation_card(bot, session, space, allocation)
        return
    if tx.category_id != category_before:  # человек поправил категорию — запомнить (В8)
        await hints.remember_record(session, space, tx)
    await hints.remember_currency_fix(session, space, tx, currency_before)
    await cards.refresh_card(bot, session, space, tx)
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, chat_id, tx.category_id, tx.spent_at)


async def _download(bot: Bot, file_id: str) -> Audio:
    data = await bot.download(file_id)
    assert data is not None
    return Audio(data.read())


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
    result = await parse_inbound(bot, session, deps, space, inbound)
    if result is None:
        if attempts < deps.settings.llm_retry_max_attempts:
            await inbound_repo.update_fields(session, space.id, inbound.id, attempts=attempts)
            return
        await inbound_repo.update_fields(
            session, space.id, inbound.id, attempts=attempts, status="failed"
        )
        try:
            if inbound.reply_message_id is not None:
                await bot.edit_message_text(
                    text=texts(space).PARSE_FAILED,
                    chat_id=inbound.chat_id,
                    message_id=inbound.reply_message_id,
                )
            else:
                await sending.send(
                    bot,
                    space,
                    inbound.chat_id,
                    texts(space).PARSE_FAILED,
                    reply_parameters=sending.reply_to(inbound.message_id),
                )
        except TelegramAPIError:
            pass
        log.warning("message failed", extra={"inbound_id": inbound.id, "attempts": attempts})
        return
    await inbound_repo.update_fields(session, space.id, inbound.id, attempts=attempts)
    await deliver(bot, session, space, inbound, author, result)  # «Разбор задерживается» → карточка
