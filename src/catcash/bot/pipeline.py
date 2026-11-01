"""Конвейер обработки сообщения о деньгах (SPEC 8.3, 7.6, 7.7).

Общий для хендлеров (новое и отредактированное сообщение, reply на карточку) и задачи llm_retry.
"""

import json
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ReplyParameters
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot import formatting, keyboards, sending
from catcash.bot.ratelimit import RateLimiter, Verdict
from catcash.config import Settings
from catcash.db.models import BudgetAllocation, InboundMessage, Space, Transaction, User
from catcash.llm import parser
from catcash.llm.client import Audio, LLMClient, LLMError, LLMResponse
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

MAX_VOICE_SECONDS = 60
# Ответ на переспрос без reply: следующее сообщение того же автора не позже этого (SPEC 8.3)
CLARIFICATION_WINDOW = timedelta(minutes=15)
MAX_DIALOG_DEPTH = 3  # сколько прежних переспросов цепочки видит модель

ParseResult = tuple[parser.Outcome, LLMResponse[ParsedMessage], Catalog]


@dataclass(frozen=True)
class Deps:
    llm: LLMClient
    settings: Settings
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(0, 0))

    @classmethod
    def create(cls, llm: LLMClient, settings: Settings) -> "Deps":
        limiter = RateLimiter(settings.rate_limit_messages, settings.rate_limit_window_seconds)
        return cls(llm, settings, limiter)


async def allowed(
    bot: Bot, deps: Deps, space: Space, author: User, chat_id: int, message_id: int
) -> bool:
    """Защита от спама до вызова LLM: лишнее сообщение не разбирается и не записывается."""
    verdict = deps.limiter.check(author.id)
    if verdict is Verdict.ALLOW:
        return True
    log.warning("rate limited", extra={"user_id": author.id, "verdict": verdict.value})
    if verdict is Verdict.WARN:
        await sending.send(
            bot, space, chat_id, _t(space).RATE_LIMITED, reply_parameters=_reply_to(message_id)
        )
    return False


def _t(space: Space) -> i18n.Texts:
    """Тексты на языке спейса: всё, что бот пишет в чат спейса (SPEC 16)."""
    return i18n.get(space.language)


def _jsonable(data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(
        json.dumps(data, default=lambda o: float(o) if isinstance(o, Decimal) else str(o))
    )


def _reply_to(message_id: int) -> ReplyParameters:
    return ReplyParameters(message_id=message_id, allow_sending_without_reply=True)


async def render_card(session: AsyncSession, space: Space, tx: Transaction) -> str:
    author = await users_repo.get(session, tx.user_id)
    editor = await users_repo.get(session, tx.updated_by_user_id) if tx.updated_by_user_id else None
    category = await categories_repo.get(session, space.id, tx.category_id)
    extra = await budgets.extra_balance(session, space.id) if tx.type == "INCOME" else None
    return formatting.transaction_card(
        tx,
        _t(space),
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
            reply_markup=keyboards.transaction_card(tx.id, _t(space)),
        )
    except TelegramAPIError as exc:  # «message is not modified», карточку удалили и т.п.
        log.info("card not refreshed", extra={"tx_id": tx.id, "error": type(exc).__name__})


async def _mark_card_deleted(bot: Bot, space: Space, tx: Transaction, name: str) -> None:
    if tx.source_chat_id is None or tx.bot_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=_t(space).deleted_card(name),
            chat_id=tx.source_chat_id,
            message_id=tx.bot_message_id,
        )
    except TelegramAPIError:
        pass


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
            text = (outcome.parsed.transcript or "").strip() or _t(space).VOICE_PLACEHOLDER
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
            outcome = parser.Outcome("unclear", outcome.parsed, _t(space).QUESTION_UNCLEAR)
    return outcome, response, catalog


@dataclass
class Existing:
    """Записи, уже созданные из этого исходного сообщения (повтор, правка, доразбор)."""

    txs: list[Transaction]
    allocations: list[BudgetAllocation]

    @property
    def single_tx(self) -> Transaction | None:
        return self.txs[0] if len(self.txs) == 1 and not self.allocations else None

    @property
    def single_allocation(self) -> BudgetAllocation | None:
        return self.allocations[0] if len(self.allocations) == 1 and not self.txs else None


async def _dialog(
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


async def _answered(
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


async def _existing(session: AsyncSession, space: Space, inbound: InboundMessage) -> Existing:
    return Existing(
        await transactions_repo.list_by_source(
            session, space.id, inbound.chat_id, inbound.message_id
        ),
        await budgets_repo.list_allocations_by_source(
            session, space.id, inbound.chat_id, inbound.message_id
        ),
    )


async def _drop_tx(bot: Bot, session: AsyncSession, space: Space, tx: Transaction, user: User):
    await records.soft_delete(session, space, tx, user.id, datetime.now(UTC))
    await _mark_card_deleted(bot, space, tx, user.first_name)


async def _drop_allocation(
    bot: Bot, session: AsyncSession, space: Space, allocation: BudgetAllocation, user: User
) -> None:
    await records.delete_allocation(session, space, allocation, datetime.now(UTC))
    await _edit_quietly(
        bot, allocation.source_chat_id, allocation.bot_message_id,
        _t(space).allocation_deleted(user.first_name),
    )  # fmt: skip
    await notify_alert(bot, session, space, allocation.source_chat_id, allocation.category_id,
                       datetime.now(UTC))  # fmt: skip


async def _drop_all(
    bot: Bot, session: AsyncSession, space: Space, existing: Existing, user: User
) -> None:
    for tx in existing.txs:
        await _drop_tx(bot, session, space, tx, user)
    for allocation in existing.allocations:
        await _drop_allocation(bot, session, space, allocation, user)


async def deliver(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    result: ParseResult,
) -> None:
    """Сохраняет запись (или несколько) или переспрашивает; обновляет inbound_messages.

    Ответ на переспрос: запись — от автора первого сообщения цепочки, raw_text — весь диалог.
    """
    outcome, response, catalog = result
    existing = await _existing(session, space, inbound)
    chain = await _dialog(session, space, inbound)
    raw_text = " / ".join([*(m.text for m in chain), inbound.text])
    if chain and chain[0].user_id != author.id:
        author = await users_repo.get(session, chain[0].user_id) or author
    fields: dict[str, Any] = {
        "model": response.model,
        "llm_response": _jsonable(response.data),
        "latency_ms": response.latency_ms,
        "clarification": None,
        "clarification_message_id": None,
    }
    reply = _reply_to(inbound.message_id)

    if outcome.kind in ("record", "allocation"):
        try:
            await _save_one(
                bot, session, space, inbound, author, outcome, catalog, existing, raw_text
            )
            kind = "transaction" if outcome.kind == "record" else "allocation"
            fields.update(status="parsed", result_kind=kind)
        except currency.UnsupportedCurrencyError as exc:
            # нет курса базовой валюты или курс пропал между проверкой и сохранением
            text = _t(space).unknown_currency(exc.currency)
            asked = await sending.send(bot, space, inbound.chat_id, text, reply_parameters=reply)
            fields.update(
                status="unclear",
                result_kind="unclear",
                clarification=text,
                clarification_message_id=asked.message_id,
            )
    elif outcome.kind == "multiple" and outcome.parts:
        # агент-делитель: старые записи этого сообщения — прочь, каждую новую — своей карточкой
        await _drop_all(bot, session, space, existing, author)
        saved, problems = 0, []
        for part in outcome.parts:
            try:
                if part.kind in ("record", "allocation"):
                    await _create(bot, session, space, inbound, author, part, catalog, raw_text)
                    saved += 1
                    continue
                problem = part.reply or _t(space).UNCLEAR
            except currency.UnsupportedCurrencyError as exc:
                problem = _t(space).unknown_currency(exc.currency)
            problems.append(_t(space).split_problem(part.parsed.note, part.parsed.amount, problem))
        if problems:
            await sending.send(
                bot,
                space,
                inbound.chat_id,
                _t(space).split_not_saved(problems),
                reply_parameters=reply,
            )
        fields.update(status="parsed" if saved else "unclear", result_kind="multiple")
    else:
        # вопрос, переспрос — или исходное сообщение отредактировали, и записей в нём больше нет
        await _drop_all(bot, session, space, existing, author)
        if outcome.kind == "question":
            assert outcome.parsed.query is not None
            text = await answer_text(
                session, space, outcome.parsed.query,
                timeutil.local_date(inbound.message_sent_at, space.timezone),
            )  # fmt: skip
        else:
            text = outcome.reply or _t(space).UNCLEAR
        sent = await sending.send(bot, space, inbound.chat_id, text, reply_parameters=reply)
        if outcome.kind == "unclear":
            # запомнить вопрос: ответ на него разберём вместе с этим сообщением
            fields.update(clarification=text, clarification_message_id=sent.message_id)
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
            "parts": len(outcome.parts),
            "latency_ms": response.latency_ms,
        },
    )


async def _save_one(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    outcome: parser.Outcome,
    catalog: Catalog,
    existing: Existing,
    raw_text: str,
) -> None:
    """Одна запись: обновить ту, что уже есть для этого сообщения, или создать заново."""
    fallback = await records.default_currency(session, space, author.id)
    if outcome.kind == "record":
        old = existing.single_tx
        if old is not None and old.type == records.TX_TYPES[outcome.parsed.intent]:
            tx = await records.update_transaction(
                session, space, catalog, old, outcome.parsed,
                editor_id=author.id, now=datetime.now(UTC), raw_text=raw_text,
                fallback_currency=fallback,
            )  # fmt: skip
            await refresh_card(bot, session, space, tx)
            if tx.type == "EXPENSE":
                await notify_alert(
                    bot, session, space, inbound.chat_id, tx.category_id, tx.spent_at
                )
            return
    else:
        old_allocation = existing.single_allocation
        if old_allocation is not None:
            allocation = await records.update_allocation(
                session, space, catalog, old_allocation, outcome.parsed,
                raw_text=raw_text, fallback_currency=fallback,
            )  # fmt: skip
            await refresh_allocation_card(bot, session, space, allocation)
            return
    # создаём новую, затем убираем прежние (тип сменился или записей было несколько)
    await _create(bot, session, space, inbound, author, outcome, catalog, raw_text)
    await _drop_all(bot, session, space, existing, author)


async def _create(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    inbound: InboundMessage,
    author: User,
    outcome: parser.Outcome,
    catalog: Catalog,
    raw_text: str,
) -> None:
    """Новая запись или добавка с карточкой ответом на исходное сообщение."""
    now = datetime.now(UTC)
    if outcome.kind == "allocation":
        allocation = await records.create_allocation(
            session, space, catalog, outcome.parsed,
            author_id=author.id, raw_text=raw_text, source_chat_id=inbound.chat_id,
            source_message_id=inbound.message_id, inbound_message_id=inbound.id, now=now,
        )  # fmt: skip
        card = await sending.send(
            bot,
            space,
            inbound.chat_id,
            await render_allocation_card(session, space, allocation),
            reply_parameters=_reply_to(inbound.message_id),
            reply_markup=keyboards.allocation_card(allocation.id, _t(space)),
        )
        await budgets_repo.update_allocation(
            session, space.id, allocation.id, bot_message_id=card.message_id
        )
        return
    tx = await records.create_transaction(
        session, space, catalog, outcome.parsed,
        author_id=author.id, raw_text=raw_text,
        message_sent_at=inbound.message_sent_at, source_chat_id=inbound.chat_id,
        source_message_id=inbound.message_id, inbound_message_id=inbound.id, now=now,
    )  # fmt: skip
    card = await sending.send(
        bot,
        space,
        inbound.chat_id,
        await render_card(session, space, tx),
        reply_parameters=_reply_to(inbound.message_id),
        reply_markup=keyboards.transaction_card(tx.id, _t(space)),
    )
    await transactions_repo.update_fields(session, space.id, tx.id, bot_message_id=card.message_id)
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, inbound.chat_id, tx.category_id, tx.spent_at)


async def budget_text(session: AsyncSession, space: Space, t: i18n.Texts | None = None) -> str:
    """/budget: бюджет открытого периода по категориям и экстра-баланс (SPEC 8.9).

    t — язык ответа, если он не язык спейса (семейный бюджет в личке, /family).
    """
    now = datetime.now(UTC)
    period = await budgets.ensure_open_period(session, space, now)
    summary = await budgets.period_summary(session, space, period)
    return formatting.budget_report(
        summary,
        t or _t(space),
        tz=space.timezone,
        base_currency=space.base_currency,
        extra_balance=await budgets.extra_balance(session, space.id),
        forecast_factor=budgets.forecast_factor(period, space.timezone, now),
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
        _t(space),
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
        _t(space),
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
        keyboards.allocation_card(allocation.id, _t(space)),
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
    await sending.send(
        bot,
        space,
        chat_id,
        formatting.alert(
            _t(space),
            category=alert.category,
            threshold=alert.threshold,
            budget=alert.budget,
            spent=alert.spent,
            pct=alert.pct,
            suggestion=alert.suggestion,
            extra_balance=alert.extra_balance,
            base_currency=space.base_currency,
            forecast=alert.forecast,
        ),
    )


async def _voice(bot: Bot, inbound: InboundMessage) -> Audio | None:
    """Байты голосового по file_id (Telegram хранит файл, его можно скачать и при доразборе)."""
    if inbound.input_kind != "voice" or not inbound.voice_file_id:
        return None
    data = await bot.download(inbound.voice_file_id)
    assert data is not None
    return Audio(data.read())


async def _parse_inbound(
    bot: Bot, session: AsyncSession, deps: Deps, space: Space, inbound: InboundMessage
) -> ParseResult | None:
    """Разбор входящего (текст или голос); у голосового в inbound.text кладём расшифровку."""
    try:
        audio = await _voice(bot, inbound)
    except TelegramAPIError:
        log.warning("voice download failed", extra={"inbound_id": inbound.id})
        return None
    dialog = tuple(
        parser.Turn(m.text, m.clarification or "") for m in await _dialog(session, space, inbound)
    )
    result = await run_parse(
        session, deps, space, inbound.text, inbound.message_sent_at, audio=audio, dialog=dialog
    )
    if result is not None and audio is not None:
        transcript = (result[0].parsed.transcript or "").strip() or _t(space).VOICE_PLACEHOLDER
        await inbound_repo.update_fields(session, space.id, inbound.id, text=transcript)
        inbound.text = transcript
    return result


async def process_inbound(
    bot: Bot,
    session: AsyncSession,
    deps: Deps,
    space: Space,
    author: User,
    inbound: InboundMessage,
) -> None:
    result = await _parse_inbound(bot, session, deps, space, inbound)
    if result is None:
        wait = await sending.send(
            bot,
            space,
            inbound.chat_id,
            _t(space).WAIT,
            reply_parameters=_reply_to(inbound.message_id),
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
    reply_to_message_id: int | None = None,
) -> None:
    if len(text) > parser.MAX_TEXT_LENGTH:
        await sending.send(
            bot, space, chat_id, _t(space).TOO_LONG, reply_parameters=_reply_to(message_id)
        )
        return
    if not await allowed(bot, deps, space, author, chat_id, message_id):
        return
    answered = await _answered(session, space, author, chat_id, reply_to_message_id, sent_at)
    inbound = await inbound_repo.insert_new(
        session,
        space_id=space.id,
        user_id=author.id,
        chat_id=chat_id,
        message_id=message_id,
        text=text,
        message_sent_at=sent_at,
        answers_inbound_id=answered.id if answered else None,
    )
    if inbound is None:  # повторная доставка апдейта
        return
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
            bot, space, chat_id, _t(space).VOICE_TOO_LONG, reply_parameters=_reply_to(message_id)
        )
        return
    if not await allowed(bot, deps, space, author, chat_id, message_id):
        return
    answered = await _answered(session, space, author, chat_id, reply_to_message_id, sent_at)
    inbound = await inbound_repo.insert_new(
        session,
        space_id=space.id,
        user_id=author.id,
        chat_id=chat_id,
        message_id=message_id,
        text=_t(space).VOICE_PLACEHOLDER,
        message_sent_at=sent_at,
        input_kind="voice",
        voice_file_id=file_id,
        answers_inbound_id=answered.id if answered else None,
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
        await sending.send(
            bot, space, chat_id, _t(space).TOO_LONG, reply_parameters=_reply_to(message_id)
        )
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
) -> None:
    """Reply на карточку: «не 1200, а 1100», «это было 13 октября», «это в кафе» (SPEC 7.6)."""
    if not await allowed(bot, deps, space, editor, chat_id, message_id):
        return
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
        outcome, _ = await parser.parse_correction(deps.llm, ctx, snapshot, text)
    except LLMError:
        await sending.send(bot, space, chat_id, _t(space).CORRECTION_FAILED, reply_parameters=reply)
        return
    if outcome.kind in ("unclear", "multiple"):
        await sending.send(
            bot, space, chat_id, outcome.reply or _t(space).UNCLEAR, reply_parameters=reply
        )
        return
    if outcome.kind != ("allocation" if is_allocation else "record"):
        await sending.send(bot, space, chat_id, _t(space).TYPE_CHANGE, reply_parameters=reply)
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
        await sending.send(bot, space, chat_id, _t(space).TYPE_CHANGE, reply_parameters=reply)
        return
    except currency.UnsupportedCurrencyError as exc:
        await sending.send(
            bot, space, chat_id, _t(space).unknown_currency(exc.currency), reply_parameters=reply
        )
        return
    if isinstance(record, BudgetAllocation):
        await refresh_allocation_card(bot, session, space, allocation)
        return
    await refresh_card(bot, session, space, tx)
    if tx.type == "EXPENSE":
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
    result = await _parse_inbound(bot, session, deps, space, inbound)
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
                    text=_t(space).PARSE_FAILED,
                    chat_id=inbound.chat_id,
                    message_id=inbound.wait_message_id,
                )
            else:
                await sending.send(
                    bot,
                    space,
                    inbound.chat_id,
                    _t(space).PARSE_FAILED,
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
