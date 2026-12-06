"""Бюджет по фактическим тратам (specs/v2.md В12): если шаблона нет, а трат уже достаточно,
бот предлагает шаблон из средних трат по категориям."""

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Category, Space
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import budgets, timeutil

MIN_AGE = timedelta(days=14)  # первая запись старше
MIN_EXPENSES = 10
WINDOW_DAYS = 92  # до 3 последних месяцев
DECLINE_PAUSE = timedelta(days=30)  # «Не надо» — не предлагать 30 дней
DAYS_PER_MONTH = Decimal("30.4")
SMALL = Decimal(10000)  # до 10 000 — округление вверх до 100, выше — до 1 000


def round_up(value: Decimal) -> Decimal:
    step = Decimal(100) if value <= SMALL else Decimal(1000)
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def _midnight_utc(day: date, tz: str) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(tz)).astimezone(UTC)


async def suggestion(
    session: AsyncSession, space: Space, now: datetime
) -> list[tuple[Category, Decimal]]:
    """Шаблон по тратам или [] — предлагать нечего: шаблон уже есть, отказ меньше 30 дней
    назад, трат мало или они моложе 14 дней. Среднее в месяц — по полным дням данных
    (от дня первой траты, но не раньше 92 дней назад, до вчера включительно)."""
    if await budgets_repo.list_defaults(session, space.id):
        return []
    declined = space.budget_suggest_declined_at
    if declined is not None and now - declined < DECLINE_PAUSE:
        return []
    first, count = await transactions_repo.expense_stats(session, space.id)
    if first is None or count < MIN_EXPENSES or now - first < MIN_AGE:
        return []
    today = timeutil.local_date(now, space.timezone)
    start = max(timeutil.local_date(first, space.timezone), today - timedelta(days=WINDOW_DAYS))
    days = (today - start).days
    if days <= 0:
        return []
    spent = await transactions_repo.spent_by_category(
        session, space.id, _midnight_utc(start, space.timezone),
        _midnight_utc(today, space.timezone),
    )  # fmt: skip
    items = [
        (category, round_up(Decimal(spent[category.id]) * DAYS_PER_MONTH / days))
        for category in await categories_repo.list_active(session, space.id, "expense")
        if spent.get(category.id)
    ]
    return sorted(items, key=lambda item: item[1], reverse=True)


async def save(
    session: AsyncSession, space: Space, now: datetime
) -> list[tuple[Category, Decimal]]:
    """«Сохранить»: шаблон по тратам действует сразу (В3); [] — предлагать уже нечего."""
    items = await suggestion(session, space, now)
    if items:
        await budgets.replace_template(session, space, {c.id: a for c, a in items}, now)
    return items


async def decline(session: AsyncSession, space: Space, now: datetime) -> None:
    await spaces_repo.update_space(session, space.id, budget_suggest_declined_at=now)
    space.budget_suggest_declined_at = now
