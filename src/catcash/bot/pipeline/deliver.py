"""Сохранение результата разбора: запись, добавка, ответ или переспрос (SPEC 8.3–8.5).

Записи сообщения ищутся по (source_chat_id, source_message_id), поэтому повторная доставка,
правка и доразбор обновляют их, а не создают дубли.
"""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import cards, formatting, keyboards, reconcile, sending
from catcash.bot.alerts import notify_alert
from catcash.bot.pipeline.parse import ParseResult, dialog_chain
from catcash.bot.replies import answer_text
from catcash.bot.sending import texts
from catcash.db.models import BudgetAllocation, InboundMessage, Space, Transaction, User
from catcash.llm import parser
from catcash.llm.schemas import MAX_CATEGORY_CANDIDATES
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import currency, events, records, spaces, timeutil
from catcash.services import reconcile as reconcile_service
from catcash.services.records import Catalog

log = logging.getLogger(__name__)


def _jsonable(data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(
        json.dumps(data, default=lambda o: float(o) if isinstance(o, Decimal) else str(o))
    )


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


async def respond(
    bot: Bot,
    space: Space,
    inbound: InboundMessage,
    text: str,
    markup: Any = None,
    parse_mode: str | None = None,
) -> int:
    """Ответ на сообщение: первый — правкой «Записываю…», следующие — новыми сообщениями.

    Возвращает id сообщения с ответом (карточка, переспрос, ответ на вопрос).
    """
    progress = inbound.reply_message_id
    if progress is not None:
        inbound.reply_message_id = None
        try:
            await bot.edit_message_text(
                text=text, chat_id=inbound.chat_id, message_id=progress, reply_markup=markup,
                parse_mode=parse_mode,
            )  # fmt: skip
            return progress
        except TelegramAPIError as exc:  # «Записываю…» удалили или оно слишком старое
            log.info("progress not edited", extra={"inbound_id": inbound.id,
                                                   "error": type(exc).__name__})  # fmt: skip
    sent = await sending.send(
        bot, space, inbound.chat_id, text,
        reply_parameters=sending.reply_to(inbound.message_id), reply_markup=markup,
        parse_mode=parse_mode,
    )  # fmt: skip
    return sent.message_id


def _clarify_markup(outcome: parser.Outcome, catalog: Catalog, t: Any) -> Any:
    """Кнопки-ответы на переспрос: расход/доход или категории-кандидаты (specs/v2 В10)."""
    parsed = outcome.parsed
    if parsed.clarification_kind == "type":
        return keyboards.clarify_type(t)
    if parsed.clarification_kind == "category" and parsed.category_candidates:
        found = [catalog.by_name(name) for name in parsed.category_candidates]
        unique = list({c.id: c for c in found if c is not None}.values())
        if unique:
            return keyboards.clarify_categories(unique[:MAX_CATEGORY_CANDIDATES])
    return None


async def _balance_question(
    session: AsyncSession, space: Space, outcome: parser.Outcome, t: Any
) -> tuple[str, Any]:
    """«баланс 152000» → вопрос сверки с кнопками; ничего не сохраняется (specs/v2 В19)."""
    parsed = outcome.parsed
    assert parsed.amount is not None
    try:
        target = await reconcile_service.target_in_base(
            session, space, parsed.amount, parsed.currency, datetime.now(UTC)
        )
    except currency.UnsupportedCurrencyError as exc:
        return t.unknown_currency(exc.currency), None
    return await reconcile.question(session, space, target, t)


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
    await cards.mark_card_deleted(bot, space, tx, user.first_name)


async def _drop_allocation(
    bot: Bot, session: AsyncSession, space: Space, allocation: BudgetAllocation, user: User
) -> None:
    await records.delete_allocation(session, space, allocation, datetime.now(UTC))
    await cards.edit_quietly(
        bot, allocation.source_chat_id, allocation.bot_message_id,
        texts(space).allocation_deleted(user.first_name),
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
    t = texts(space)
    existing = await _existing(session, space, inbound)
    chain = await dialog_chain(session, space, inbound)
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

    if outcome.kind in ("record", "allocation"):
        try:
            await _save_one(
                bot, session, space, inbound, author, outcome, catalog, existing, raw_text
            )
            kind = "transaction" if outcome.kind == "record" else "allocation"
            fields.update(status="parsed", result_kind=kind)
        except (
            currency.UnsupportedCurrencyError,
            records.MissingCategoryError,
            records.FundShortError,
        ) as exc:
            # нет курса базовой валюты (или курс пропал между проверкой и сохранением);
            # у спейса нет фондов накоплений; в фонде-источнике переноса меньше суммы
            text = _save_problem(exc, space, t)
            fields.update(
                status="unclear",
                result_kind="unclear",
                clarification=text,
                clarification_message_id=await respond(bot, space, inbound, text),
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
                problem = part.reply or t.UNCLEAR
            except (
                currency.UnsupportedCurrencyError,
                records.MissingCategoryError,
                records.FundShortError,
            ) as exc:
                problem = _save_problem(exc, space, t)
            problems.append(t.split_problem(part.parsed.note, part.parsed.amount, problem))
        if problems:
            await respond(bot, space, inbound, t.split_not_saved(problems))
        fields.update(status="parsed" if saved else "unclear", result_kind="multiple")
    else:
        # вопрос, переспрос — или исходное сообщение отредактировали, и записей в нём больше нет
        await _drop_all(bot, session, space, existing, author)
        markup, parse_mode = None, None
        if outcome.kind == "question":
            assert outcome.parsed.query is not None
            text = await answer_text(
                session, space, outcome.parsed.query,
                timeutil.local_date(inbound.message_sent_at, space.timezone),
            )  # fmt: skip
            parse_mode = formatting.HTML
        elif outcome.kind == "set_balance":
            text, markup = await _balance_question(session, space, outcome, t)
        else:
            text = outcome.reply or t.UNCLEAR
        if outcome.kind == "unclear":
            markup = _clarify_markup(outcome, catalog, t)
        sent_id = await respond(bot, space, inbound, text, markup, parse_mode)
        if outcome.kind == "unclear":
            # запомнить вопрос: ответ на него разберём вместе с этим сообщением
            fields.update(clarification=text, clarification_message_id=sent_id)
        if outcome.kind in ("unclear", "multiple"):
            fields.update(status="unclear", result_kind=outcome.kind)
        else:
            fields.update(status="parsed", result_kind=outcome.kind)

    if inbound.reply_message_id is not None:
        # «Записываю…» не понадобилось (обновили уже существующую карточку) — убрать
        await cards.delete_quietly(bot, inbound.chat_id, inbound.reply_message_id)
        inbound.reply_message_id = None
    fields["reply_message_id"] = None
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


def _save_problem(exc: Exception, space: Space, t: Any) -> str:
    """Почему запись не сохранилась — текст для человека."""
    if isinstance(exc, currency.UnsupportedCurrencyError):
        return t.unknown_currency(exc.currency)
    if isinstance(exc, records.FundShortError):
        label = formatting.category_label(exc.fund)
        return t.fund_short(label, formatting.money(exc.available, space.base_currency, t))
    return t.NO_FUNDS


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
        transfer = bool(outcome.parsed.from_category)  # перенос — две записи, только заново
        if old is not None and old.type == records.TX_TYPES[outcome.parsed.intent] and not transfer:
            tx = await records.update_transaction(
                session, space, catalog, old, outcome.parsed,
                editor_id=author.id, now=datetime.now(UTC), raw_text=raw_text,
                fallback_currency=fallback,
            )  # fmt: skip
            await cards.refresh_card(bot, session, space, tx)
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
            await cards.refresh_allocation_card(bot, session, space, allocation)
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
        card_id = await respond(
            bot, space, inbound,
            await cards.render_allocation_card(session, space, allocation),
            keyboards.allocation_card(allocation.id, texts(space)), formatting.HTML,
        )  # fmt: skip
        await budgets_repo.update_allocation(
            session, space.id, allocation.id, bot_message_id=card_id
        )
        return
    # первая запись после нового онбординга — один раз рассказать, что ещё умеет бот (v2 В2)
    tips = not await transactions_repo.space_has_entries(
        session, space.id
    ) and await events.happened(session, "onboarding_done", space.id)
    tx = await records.create_transaction(
        session, space, catalog, outcome.parsed,
        author_id=author.id, raw_text=raw_text,
        message_sent_at=inbound.message_sent_at, source_chat_id=inbound.chat_id,
        source_message_id=inbound.message_id, inbound_message_id=inbound.id, now=now,
    )  # fmt: skip
    await records.split_withdrawal(session, space, catalog, tx)  # из фонда больше, чем было
    t = texts(space)
    text, markup = await cards.render_card(session, space, tx), keyboards.card_for(tx, t)
    suggested = (
        await spaces.take_suggestion(session, space, outcome.suggest, now)
        if outcome.suggest
        else None
    )
    if suggested is not None:  # трата явно про скрытую категорию каталога (specs/v2 В9)
        text += "\n" + t.suggest_category(formatting.label(suggested))
        markup = keyboards.suggestion(tx, suggested, t)
        await events.track(
            session, "suggestion_shown", user_id=author.id, space_id=space.id, kind="category"
        )
    card_id = await respond(bot, space, inbound, text, markup, formatting.HTML)
    await transactions_repo.update_fields(session, space.id, tx.id, bot_message_id=card_id)
    if tips:
        await sending.send(bot, space, inbound.chat_id, texts(space).FIRST_RECORD_TIPS)
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, inbound.chat_id, tx.category_id, tx.spent_at)
