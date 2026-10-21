"""Периоды, лимиты, экстра-баланс (SPEC 6.1, 6.2)."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import BudgetPeriod, Space
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import timeutil


async def ensure_open_period(session: AsyncSession, space: Space, now: datetime) -> BudgetPeriod:
    """Возвращает открытый период спейса; если его нет — открывает текущий по шаблону.

    Закрытие истёкшего периода — задача period_roll (этап 4), здесь не делается.
    """
    period = await budgets_repo.get_open_period(session, space.id)
    if period is not None:
        return period
    start, end = timeutil.period_bounds(
        timeutil.local_date(now, space.timezone), space.timezone, space.month_start_day
    )
    period = await budgets_repo.create_period(session, space.id, start, end, "open")
    await budgets_repo.copy_defaults_to_limits(session, space.id, period.id)
    return period


async def realign_open_period(session: AsyncSession, space: Space, now: datetime) -> bool:
    """Пересчитывает границы открытого периода под текущий пояс спейса.

    Только для спейса без записей (онбординг): иначе смена пояса действует со следующего периода.
    """
    if await transactions_repo.space_has_records(session, space.id):
        return False
    period = await budgets_repo.get_open_period(session, space.id)
    if period is None:
        return False
    start, end = timeutil.period_bounds(
        timeutil.local_date(now, space.timezone), space.timezone, space.month_start_day
    )
    if (period.period_start, period.period_end) != (start, end):
        await budgets_repo.set_period_bounds(session, space.id, period.id, start, end)
    return True
