from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import (
    AlertRule,
    BudgetAllocation,
    BudgetDefault,
    BudgetLimit,
    BudgetPeriod,
    Transaction,
)


async def create_alert_rules(session: AsyncSession, space_id: int, thresholds: list[int]) -> None:
    if thresholds:
        await session.execute(
            insert(AlertRule), [{"space_id": space_id, "threshold_pct": t} for t in thresholds]
        )


async def list_alert_thresholds(session: AsyncSession, space_id: int) -> list[int]:
    stmt = (
        select(AlertRule.threshold_pct)
        .where(AlertRule.space_id == space_id)
        .order_by(AlertRule.threshold_pct)
    )
    return list((await session.execute(stmt)).scalars())


async def get_open_period(session: AsyncSession, space_id: int) -> BudgetPeriod | None:
    stmt = select(BudgetPeriod).where(
        BudgetPeriod.space_id == space_id, BudgetPeriod.status == "open"
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def create_period(
    session: AsyncSession, space_id: int, start: datetime, end: datetime, status: str
) -> BudgetPeriod:
    period = BudgetPeriod(space_id=space_id, period_start=start, period_end=end, status=status)
    session.add(period)
    await session.flush()
    return period


async def copy_defaults_to_limits(session: AsyncSession, space_id: int, period_id: int) -> None:
    """Лимиты нового периода — копия шаблона budget_defaults на момент открытия."""
    source = select(BudgetDefault.category_id, BudgetDefault.amount).where(
        BudgetDefault.space_id == space_id
    )
    rows = (await session.execute(source)).all()
    if rows:
        await session.execute(
            insert(BudgetLimit),
            [{"budget_period_id": period_id, "category_id": c, "amount": a} for c, a in rows],
        )


async def list_limits(session: AsyncSession, space_id: int, period_id: int) -> list[BudgetLimit]:
    stmt = (
        select(BudgetLimit)
        .join(BudgetPeriod, BudgetPeriod.id == BudgetLimit.budget_period_id)
        .where(BudgetPeriod.space_id == space_id, BudgetLimit.budget_period_id == period_id)
    )
    return list((await session.execute(stmt)).scalars())


async def set_period_bounds(
    session: AsyncSession, space_id: int, period_id: int, start: datetime, end: datetime
) -> None:
    await session.execute(
        update(BudgetPeriod)
        .where(BudgetPeriod.space_id == space_id, BudgetPeriod.id == period_id)
        .values(period_start=start, period_end=end)
        .execution_options(synchronize_session="fetch")
    )


async def find_period_covering(
    session: AsyncSession, space_id: int, moment: datetime
) -> BudgetPeriod | None:
    stmt = select(BudgetPeriod).where(
        BudgetPeriod.space_id == space_id,
        BudgetPeriod.period_start <= moment,
        BudgetPeriod.period_end > moment,
    )
    return (await session.execute(stmt)).scalars().first()


async def closed_leftover_and_allocations(session: AsyncSession, space_id: int) -> tuple[Any, Any]:
    """(Σ leftover закрытых периодов, Σ добавок по всем периодам) — формулы SPEC 6.1."""
    limits = (
        select(func.coalesce(func.sum(BudgetLimit.amount), 0))
        .where(BudgetLimit.budget_period_id == BudgetPeriod.id)
        .scalar_subquery()
    )
    allocated = (
        select(func.coalesce(func.sum(BudgetAllocation.base_amount), 0))
        .where(
            BudgetAllocation.budget_period_id == BudgetPeriod.id,
            BudgetAllocation.deleted_at.is_(None),
        )
        .scalar_subquery()
    )
    spent = (
        select(func.coalesce(func.sum(Transaction.base_amount), 0))
        .where(
            Transaction.space_id == BudgetPeriod.space_id,
            Transaction.type == "EXPENSE",
            Transaction.deleted_at.is_(None),
            Transaction.spent_at >= BudgetPeriod.period_start,
            Transaction.spent_at < BudgetPeriod.period_end,
        )
        .scalar_subquery()
    )
    leftover_stmt = select(func.coalesce(func.sum(limits + allocated - spent), 0)).where(
        BudgetPeriod.space_id == space_id, BudgetPeriod.status == "closed"
    )
    allocated_stmt = select(func.coalesce(func.sum(BudgetAllocation.base_amount), 0)).where(
        BudgetAllocation.space_id == space_id, BudgetAllocation.deleted_at.is_(None)
    )
    leftover = (await session.execute(leftover_stmt)).scalar_one()
    allocated_total = (await session.execute(allocated_stmt)).scalar_one()
    return leftover, allocated_total


async def list_allocations(session: AsyncSession, space_id: int) -> list[BudgetAllocation]:
    stmt = (
        select(BudgetAllocation)
        .where(BudgetAllocation.space_id == space_id)
        .order_by(BudgetAllocation.id)
    )
    return list((await session.execute(stmt)).scalars())


async def count_live_allocations(session: AsyncSession, space_id: int) -> int:
    stmt = select(func.count()).where(
        BudgetAllocation.space_id == space_id, BudgetAllocation.deleted_at.is_(None)
    )
    return (await session.execute(stmt)).scalar_one()
