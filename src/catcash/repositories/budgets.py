from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import (
    AlertEvent,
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


async def list_defaults(session: AsyncSession, space_id: int) -> dict[int, Any]:
    stmt = select(BudgetDefault.category_id, BudgetDefault.amount).where(
        BudgetDefault.space_id == space_id
    )
    return {c: a for c, a in (await session.execute(stmt)).all()}


async def replace_defaults(session: AsyncSession, space_id: int, amounts: dict[int, Any]) -> None:
    await session.execute(delete(BudgetDefault).where(BudgetDefault.space_id == space_id))
    if amounts:
        await session.execute(
            insert(BudgetDefault),
            [{"space_id": space_id, "category_id": c, "amount": a} for c, a in amounts.items()],
        )


async def limits_by_category(
    session: AsyncSession, space_id: int, period_id: int
) -> dict[int, Any]:
    stmt = (
        select(BudgetLimit.category_id, BudgetLimit.amount)
        .join(BudgetPeriod, BudgetPeriod.id == BudgetLimit.budget_period_id)
        .where(BudgetPeriod.space_id == space_id, BudgetLimit.budget_period_id == period_id)
    )
    return {c: a for c, a in (await session.execute(stmt)).all()}


async def allocated_by_category(
    session: AsyncSession, space_id: int, period_id: int
) -> dict[int, Any]:
    stmt = (
        select(BudgetAllocation.category_id, func.sum(BudgetAllocation.base_amount))
        .where(
            BudgetAllocation.space_id == space_id,
            BudgetAllocation.budget_period_id == period_id,
            BudgetAllocation.deleted_at.is_(None),
        )
        .group_by(BudgetAllocation.category_id)
    )
    return {c: a for c, a in (await session.execute(stmt)).all()}


async def get_period(session: AsyncSession, space_id: int, period_id: int) -> BudgetPeriod | None:
    stmt = select(BudgetPeriod).where(
        BudgetPeriod.space_id == space_id, BudgetPeriod.id == period_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def close_period(
    session: AsyncSession, space_id: int, period_id: int, leftover: Any, closed_at: datetime
) -> None:
    await session.execute(
        update(BudgetPeriod)
        .where(BudgetPeriod.space_id == space_id, BudgetPeriod.id == period_id)
        .values(status="closed", leftover_snapshot=leftover, closed_at=closed_at)
        .execution_options(synchronize_session="fetch")
    )


async def create_allocation(session: AsyncSession, **values: Any) -> BudgetAllocation:
    allocation = BudgetAllocation(**values)
    session.add(allocation)
    await session.flush()
    await session.refresh(allocation)
    return allocation


async def get_allocation(
    session: AsyncSession, space_id: int, allocation_id: int
) -> BudgetAllocation | None:
    stmt = select(BudgetAllocation).where(
        BudgetAllocation.space_id == space_id, BudgetAllocation.id == allocation_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_allocation_by_bot_message(
    session: AsyncSession, space_id: int, chat_id: int, bot_message_id: int
) -> BudgetAllocation | None:
    stmt = select(BudgetAllocation).where(
        BudgetAllocation.space_id == space_id,
        BudgetAllocation.source_chat_id == chat_id,
        BudgetAllocation.bot_message_id == bot_message_id,
        BudgetAllocation.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_allocations_by_source(
    session: AsyncSession, space_id: int, chat_id: int, message_id: int
) -> list[BudgetAllocation]:
    stmt = (
        select(BudgetAllocation)
        .where(
            BudgetAllocation.space_id == space_id,
            BudgetAllocation.source_chat_id == chat_id,
            BudgetAllocation.source_message_id == message_id,
            BudgetAllocation.deleted_at.is_(None),
        )
        .order_by(BudgetAllocation.id)
    )
    return list((await session.execute(stmt)).scalars())


async def update_allocation(
    session: AsyncSession, space_id: int, allocation_id: int, **values: Any
) -> None:
    await session.execute(
        update(BudgetAllocation)
        .where(BudgetAllocation.space_id == space_id, BudgetAllocation.id == allocation_id)
        .values(**values)
        .execution_options(synchronize_session="fetch")
    )


async def sent_alert_thresholds(
    session: AsyncSession, space_id: int, period_id: int, category_id: int
) -> set[int]:
    stmt = (
        select(AlertEvent.threshold_pct)
        .join(BudgetPeriod, BudgetPeriod.id == AlertEvent.budget_period_id)
        .where(
            BudgetPeriod.space_id == space_id,
            AlertEvent.budget_period_id == period_id,
            AlertEvent.category_id == category_id,
        )
    )
    return set((await session.execute(stmt)).scalars())


async def record_alert_events(
    session: AsyncSession, period_id: int, category_id: int, thresholds: list[int]
) -> None:
    """Вызывается после get_period(space_id, period_id) — период уже проверен на спейс."""
    if not thresholds:
        return
    stmt = (
        pg_insert(AlertEvent)
        .values(
            [
                {"budget_period_id": period_id, "category_id": category_id, "threshold_pct": t}
                for t in thresholds
            ]
        )
        .on_conflict_do_nothing()
    )
    await session.execute(stmt)


async def replace_alert_rules(session: AsyncSession, space_id: int, thresholds: list[int]) -> None:
    await session.execute(delete(AlertRule).where(AlertRule.space_id == space_id))
    await create_alert_rules(session, space_id, thresholds)


async def latest_allocations(
    session: AsyncSession, space_id: int, limit: int
) -> list[BudgetAllocation]:
    stmt = (
        select(BudgetAllocation)
        .where(BudgetAllocation.space_id == space_id, BudgetAllocation.deleted_at.is_(None))
        .order_by(BudgetAllocation.created_at.desc(), BudgetAllocation.id.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())
