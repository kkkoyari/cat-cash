"""Карточки записей и добавок: текст, кнопки, обновление (SPEC 8.4–8.6)."""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards
from catcash.bot.sending import texts
from catcash.db.models import BudgetAllocation, Space, Transaction
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import budgets, records, timeutil

log = logging.getLogger(__name__)


async def render_card(session: AsyncSession, space: Space, tx: Transaction) -> str:
    author = await users_repo.get(session, tx.user_id)
    if tx.type == "SAVING":
        return await _render_saving(session, space, tx, author.first_name if author else "?")
    if tx.type == "DEBT":
        return await _render_debt(session, space, tx, author.first_name if author else "?")
    if tx.type == "ADJUSTMENT":
        return formatting.adjustment_card(
            tx,
            texts(space),
            author=author.first_name if author else "?",
            balance=await budgets.balance(session, space.id),
            base_currency=space.base_currency,
        )
    editor = await users_repo.get(session, tx.updated_by_user_id) if tx.updated_by_user_id else None
    category = await categories_repo.get(session, space.id, tx.category_id)
    balance = await budgets.balance(session, space.id) if tx.type == "INCOME" else None
    status = None
    if tx.type == "EXPENSE" and tx.category_id is not None and tx.deleted_at is None:
        period = await budgets_repo.find_period_covering(session, space.id, tx.spent_at)
        if period is not None:
            status = await budgets.category_status(session, space, period, tx.category_id)
    return formatting.transaction_card(
        tx,
        texts(space),
        category=category,
        author=author.first_name if author else "?",
        base_currency=space.base_currency,
        local_day=timeutil.local_date(tx.spent_at, space.timezone),
        today=timeutil.local_date(datetime.now(UTC), space.timezone),
        balance=balance,
        editor=editor.first_name if editor else None,
        category_status=status,
    )


async def _editor(session: AsyncSession, tx: Transaction) -> str | None:
    editor = await users_repo.get(session, tx.updated_by_user_id) if tx.updated_by_user_id else None
    return editor.first_name if editor else None


async def _render_saving(session: AsyncSession, space: Space, tx: Transaction, author: str) -> str:
    funds = await transactions_repo.fund_balances(session, space.id)
    source = await records.transfer_source(session, space, tx)
    if source is not None:  # перенос между фондами (specs/v2 В21)
        return formatting.transfer_card(
            tx,
            texts(space),
            source=await categories_repo.get(session, space.id, source.category_id),
            target=await categories_repo.get(session, space.id, tx.category_id),
            author=author,
            base_currency=space.base_currency,
            source_fund=Decimal(funds.get(source.category_id) or 0),
            target_fund=Decimal(funds.get(tx.category_id) or 0),
            editor=await _editor(session, tx),
        )
    interest = None
    for extra in await records.attached(session, space, tx):
        if extra.type != "INCOME":
            continue
        category = await categories_repo.get(session, space.id, extra.category_id)
        interest = (extra.base_amount, category)
    return formatting.saving_card(
        tx,
        texts(space),
        category=await categories_repo.get(session, space.id, tx.category_id),
        author=author,
        base_currency=space.base_currency,
        fund=Decimal(funds.get(tx.category_id) or 0),
        balance=await budgets.balance(session, space.id),
        interest=interest,
        editor=await _editor(session, tx),
    )


async def _render_debt(session: AsyncSession, space: Space, tx: Transaction, author: str) -> str:
    name = (tx.counterparty or "").lower()
    code = tx.original_currency.strip()
    after = next(
        (
            Decimal(d.owed)
            for d in await transactions_repo.debts(session, space.id)
            if d.counterparty.lower() == name and d.currency == code
        ),
        Decimal(0),
    )
    delta = tx.original_amount if tx.direction == "out" else -tx.original_amount
    if tx.deleted_at is not None:
        delta = Decimal(0)
    return formatting.debt_card(
        tx,
        texts(space),
        author=author,
        owed_before=after - delta,
        owed_after=after,
        editor=await _editor(session, tx),
    )


async def refresh_card(bot: Bot, session: AsyncSession, space: Space, tx: Transaction) -> None:
    if tx.source_chat_id is None or tx.bot_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=await render_card(session, space, tx),
            chat_id=tx.source_chat_id,
            message_id=tx.bot_message_id,
            reply_markup=keyboards.card_for(tx, texts(space)),
            parse_mode=formatting.HTML,
        )
    except TelegramAPIError as exc:  # «message is not modified», карточку удалили и т.п.
        log.info("card not refreshed", extra={"tx_id": tx.id, "error": type(exc).__name__})


async def mark_card_deleted(bot: Bot, space: Space, tx: Transaction, name: str) -> None:
    if tx.source_chat_id is None or tx.bot_message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=texts(space).deleted_card(name),
            chat_id=tx.source_chat_id,
            message_id=tx.bot_message_id,
        )
    except TelegramAPIError:
        pass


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
    balance = await budgets.balance(session, space.id)
    shortfall = Decimal(0)
    if period.status == "open":
        summary = await budgets.period_summary(session, space, period)
        shortfall = max(summary.planned_left - balance, Decimal(0))
    return formatting.allocation_card(
        allocation,
        texts(space),
        category=category,
        author=author.first_name if author else "?",
        base_currency=space.base_currency,
        month=formatting.period_month(period, space.timezone),
        category_budget=category_budget,
        balance=balance,
        shortfall=shortfall,
    )


async def refresh_allocation_card(
    bot: Bot, session: AsyncSession, space: Space, allocation: BudgetAllocation
) -> None:
    await edit_quietly(
        bot,
        allocation.source_chat_id,
        allocation.bot_message_id,
        await render_allocation_card(session, space, allocation),
        keyboards.allocation_card(allocation.id, texts(space)),
        parse_mode=formatting.HTML,
    )


async def edit_quietly(
    bot: Bot,
    chat_id: int | None,
    message_id: int | None,
    text: str,
    markup: Any = None,
    parse_mode: str | None = None,
) -> None:
    if chat_id is None or message_id is None:
        return
    try:
        await bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup,
            parse_mode=parse_mode,
        )  # fmt: skip
    except TelegramAPIError as exc:  # «message is not modified», карточку удалили и т.п.
        log.info("card not edited", extra={"message_id": message_id, "error": type(exc).__name__})


async def delete_quietly(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id, message_id)
    except TelegramAPIError:
        pass
