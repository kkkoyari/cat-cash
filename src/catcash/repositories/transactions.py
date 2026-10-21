from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import BudgetAllocation, Transaction


async def space_has_records(session: AsyncSession, space_id: int) -> bool:
    """Есть ли в спейсе хоть одна транзакция или добавка (в т.ч. удалённая)."""
    stmt = select(
        or_(
            exists().where(Transaction.space_id == space_id),
            exists().where(BudgetAllocation.space_id == space_id),
        )
    )
    return bool((await session.execute(stmt)).scalar())


async def create(session: AsyncSession, **values: Any) -> Transaction:
    tx = Transaction(**values)
    session.add(tx)
    await session.flush()
    await session.refresh(tx)
    return tx


async def get(session: AsyncSession, space_id: int, tx_id: int) -> Transaction | None:
    stmt = select(Transaction).where(Transaction.space_id == space_id, Transaction.id == tx_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_bot_message(
    session: AsyncSession, space_id: int, chat_id: int, bot_message_id: int
) -> Transaction | None:
    stmt = select(Transaction).where(
        Transaction.space_id == space_id,
        Transaction.source_chat_id == chat_id,
        Transaction.bot_message_id == bot_message_id,
        Transaction.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_source(
    session: AsyncSession, space_id: int, chat_id: int, message_id: int
) -> Transaction | None:
    stmt = select(Transaction).where(
        Transaction.space_id == space_id,
        Transaction.source_chat_id == chat_id,
        Transaction.source_message_id == message_id,
        Transaction.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def update_fields(session: AsyncSession, space_id: int, tx_id: int, **values: Any) -> None:
    await session.execute(
        update(Transaction)
        .where(Transaction.space_id == space_id, Transaction.id == tx_id)
        .values(updated_at=func.now(), **values)
        .execution_options(synchronize_session="fetch")
    )


async def sum_income(session: AsyncSession, space_id: int) -> Any:
    stmt = select(func.coalesce(func.sum(Transaction.base_amount), 0)).where(
        Transaction.space_id == space_id,
        Transaction.type == "INCOME",
        Transaction.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one()


async def sum_expenses_between(
    session: AsyncSession, space_id: int, start: datetime, end: datetime
) -> Any:
    stmt = select(func.coalesce(func.sum(Transaction.base_amount), 0)).where(
        Transaction.space_id == space_id,
        Transaction.type == "EXPENSE",
        Transaction.deleted_at.is_(None),
        Transaction.spent_at >= start,
        Transaction.spent_at < end,
    )
    return (await session.execute(stmt)).scalar_one()


async def list_all(session: AsyncSession, space_id: int) -> list[Transaction]:
    """Все транзакции спейса, включая удалённые — для пересчёта при смене базовой валюты."""
    stmt = select(Transaction).where(Transaction.space_id == space_id).order_by(Transaction.id)
    return list((await session.execute(stmt)).scalars())


async def count_live(session: AsyncSession, space_id: int) -> int:
    stmt = select(func.count()).where(
        Transaction.space_id == space_id, Transaction.deleted_at.is_(None)
    )
    return (await session.execute(stmt)).scalar_one()


async def spent_by_category(
    session: AsyncSession, space_id: int, start: datetime, end: datetime
) -> dict[int, Any]:
    stmt = (
        select(Transaction.category_id, func.sum(Transaction.base_amount))
        .where(
            Transaction.space_id == space_id,
            Transaction.type == "EXPENSE",
            Transaction.deleted_at.is_(None),
            Transaction.spent_at >= start,
            Transaction.spent_at < end,
        )
        .group_by(Transaction.category_id)
    )
    return {c: a for c, a in (await session.execute(stmt)).all()}
