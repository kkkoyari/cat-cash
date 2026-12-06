"""Разбор сообщения через LLM и цепочка переспросов (SPEC 8.3, 7.7)."""

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot.pipeline.deps import Deps
from catcash.bot.sending import texts
from catcash.db.models import InboundMessage, Space, User
from catcash.llm import parser
from catcash.llm.client import Audio, LLMError, LLMResponse
from catcash.llm.schemas import ParsedMessage
from catcash.repositories import inbound as inbound_repo
from catcash.services import records, reports
from catcash.services.records import Catalog

log = logging.getLogger(__name__)

# Ответ на переспрос без reply: следующее сообщение того же автора не позже этого (SPEC 8.3)
CLARIFICATION_WINDOW = timedelta(minutes=15)
MAX_DIALOG_DEPTH = 3  # сколько прежних переспросов цепочки видит модель

ParseResult = tuple[parser.Outcome, LLMResponse[ParsedMessage], Catalog]


async def run_parse(
    session: AsyncSession,
    deps: Deps,
    space: Space,
    text: str,
    sent_at: datetime,
    audio: Audio | None = None,
    dialog: tuple[parser.Turn, ...] = (),
) -> ParseResult | None:
    """None — LLM-роутер не справился (все звенья), сообщение уходит в pending.

    Для голосового text не используется: расшифровка приходит в outcome.parsed.transcript.
    dialog — сообщение отвечает на переспрос: прежние сообщения и вопросы бота.
    """
    catalog = await records.load_catalog(session, space)
    ctx = await records.parse_context(session, space, catalog, sent_at)
    ctx = replace(ctx, dialog=dialog)
    try:
        if audio is not None:
            outcome, response = await parser.parse_voice(deps.llm, ctx, audio)
            text = (outcome.parsed.transcript or "").strip() or texts(space).VOICE_PLACEHOLDER
        else:
            outcome, response = await parser.parse_message(deps.llm, ctx, text)
    except LLMError:
        return None
    if outcome.kind == "multiple":
        try:
            outcome, _ = await parser.split_message(deps.llm, ctx, text, outcome.parsed)
        except LLMError:
            return None  # доразберём целиком задачей llm_retry
    if outcome.kind == "question" and not reports.query_is_valid(outcome.parsed.query):
        # SPEC 8.3 п. 4: невалидный query — повторно, моделью для вопросов
        try:
            retry, retry_response = await parser.parse_message(
                deps.llm, ctx, text, purpose="questions"
            )
        except LLMError:
            retry = None
        if retry is not None and reports.query_is_valid(retry.parsed.query):
            outcome, response = retry, retry_response
        else:
            outcome = parser.Outcome("unclear", outcome.parsed, texts(space).QUESTION_UNCLEAR)
    return outcome, response, catalog


async def dialog_chain(
    session: AsyncSession, space: Space, inbound: InboundMessage
) -> list[InboundMessage]:
    """Сообщения, на переспросы к которым по цепочке отвечает inbound, — от первого (SPEC 8.3)."""
    chain: list[InboundMessage] = []
    parent_id = inbound.answers_inbound_id
    while parent_id is not None and len(chain) < MAX_DIALOG_DEPTH:
        parent = await inbound_repo.get(session, space.id, parent_id)
        if parent is None or parent.clarification is None:
            break
        chain.append(parent)
        parent_id = parent.answers_inbound_id
    return chain[::-1]


async def answered(
    session: AsyncSession,
    space: Space,
    author: User,
    chat_id: int,
    reply_to_message_id: int | None,
    sent_at: datetime,
) -> InboundMessage | None:
    """Сообщение, на переспрос к которому отвечает новое (SPEC 8.3).

    Reply на переспрос — от любого участника и в любое время; без reply — следующее сообщение
    того же автора, если его прошлое осталось без записи из-за переспроса, и не позже
    CLARIFICATION_WINDOW.
    """
    if reply_to_message_id is not None:
        asked = await inbound_repo.get_by_clarification(
            session, space.id, chat_id, reply_to_message_id
        )
        if asked is not None:
            return asked
    last = await inbound_repo.last_by_user(session, space.id, chat_id, author.id)
    if last is None or last.status != "unclear" or last.clarification_message_id is None:
        return None
    return last if sent_at - last.message_sent_at <= CLARIFICATION_WINDOW else None


async def _voice(bot: Bot, inbound: InboundMessage) -> Audio | None:
    """Байты голосового по file_id (Telegram хранит файл, его можно скачать и при доразборе)."""
    if inbound.input_kind != "voice" or not inbound.voice_file_id:
        return None
    data = await bot.download(inbound.voice_file_id)
    assert data is not None
    return Audio(data.read())


async def parse_inbound(
    bot: Bot, session: AsyncSession, deps: Deps, space: Space, inbound: InboundMessage
) -> ParseResult | None:
    """Разбор входящего (текст или голос); у голосового в inbound.text кладём расшифровку."""
    try:
        audio = await _voice(bot, inbound)
    except TelegramAPIError:
        log.warning("voice download failed", extra={"inbound_id": inbound.id})
        return None
    dialog = tuple(
        parser.Turn(m.text, m.clarification or "")
        for m in await dialog_chain(session, space, inbound)
    )
    result = await run_parse(
        session, deps, space, inbound.text, inbound.message_sent_at, audio=audio, dialog=dialog
    )
    if result is not None and audio is not None:
        transcript = (result[0].parsed.transcript or "").strip() or texts(space).VOICE_PLACEHOLDER
        await inbound_repo.update_fields(session, space.id, inbound.id, text=transcript)
        inbound.text = transcript
    return result
