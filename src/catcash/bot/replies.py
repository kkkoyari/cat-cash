"""Тексты ответов: /budget и вопрос свободным текстом (SPEC 8.8, 8.9)."""

from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot import formatting
from catcash.bot.sending import texts
from catcash.db.models import Space
from catcash.llm.schemas import Query
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import budget_suggest, budgets, events, records, reports


async def budget_text(session: AsyncSession, space: Space, t: i18n.Texts | None = None) -> str:
    """/budget: бюджет открытого периода по категориям, баланс и покрытие плана (SPEC 8.9).

    t — язык ответа, если он не язык спейса (семейный бюджет в личке, /family).
    """
    now = datetime.now(UTC)
    period = await budgets.ensure_open_period(session, space, now)
    summary = await budgets.period_summary(session, space, period)
    t = t or texts(space)
    text = formatting.budget_report(
        summary,
        t,
        tz=space.timezone,
        base_currency=space.base_currency,
        balance=await budgets.balance(session, space.id),
        forecast_factor=budgets.forecast_factor(period, space.timezone, now),
    )
    funds = formatting.funds_line(await records.fund_balances(session, space), t)
    return f"{text}\n{funds}" if funds else text


async def suggestion_text(
    session: AsyncSession, space: Space, t: i18n.Texts, user_id: int | None
) -> str | None:
    """Текст предложения или None; показ пишется в events."""
    items = await budget_suggest.suggestion(session, space, datetime.now(UTC))
    if not items:
        return None
    await events.track(
        session, "suggestion_shown", user_id=user_id, space_id=space.id, kind="budget"
    )
    return formatting.budget_suggestion(items, space.base_currency, t)


async def debts_text(session: AsyncSession, space: Space, t: i18n.Texts | None = None) -> str:
    """/debts и «кто мне должен?»: кто кому сколько в валюте долга (specs/v2 В6)."""
    return formatting.debts_text(
        await transactions_repo.debts(session, space.id), t or texts(space)
    )


async def balance_text(session: AsyncSession, space: Space) -> str:
    """«какой у меня баланс?»: баланс и покрытие плана, если бюджет задан (specs/v2 В20)."""
    period = await budgets.ensure_open_period(session, space, datetime.now(UTC))
    summary = await budgets.period_summary(session, space, period)
    return formatting.balance_answer(
        await budgets.balance(session, space.id),
        summary.planned_left if summary.budget_total > 0 else None,
        texts(space),
        base_currency=space.base_currency,
    )


async def savings_text(session: AsyncSession, space: Space) -> str:
    """«покажи накопления»: фонды с остатками и итог (specs/v2 В20)."""
    return formatting.savings_answer(
        await records.fund_balances(session, space), texts(space), base_currency=space.base_currency
    )


async def answer_text(session: AsyncSession, space: Space, query: Query, today: date) -> str:
    """Вопрос свободным текстом → один из заранее написанных запросов (SPEC 8.8)."""
    if query.metric == "debts":
        return await debts_text(session, space)
    if query.metric == "balance":
        return await balance_text(session, space)
    if query.metric == "budget":
        return await budget_text(session, space)
    if query.metric == "savings":
        return await savings_text(session, space)
    answer = await reports.answer_query(session, space, query, today)
    authors = {u.id: u.first_name for u in await spaces_repo.list_active_members(session, space.id)}
    for tx in answer.rows:
        if tx.user_id not in authors:
            user = await users_repo.get(session, tx.user_id)
            authors[tx.user_id] = user.first_name if user else "?"
    categories = {c.id: c for c in await categories_repo.list_all(session, space.id)}
    return formatting.query_answer(
        answer,
        texts(space),
        base_currency=space.base_currency,
        today=today,
        tz=space.timezone,
        authors=authors,
        categories=categories,
    )
