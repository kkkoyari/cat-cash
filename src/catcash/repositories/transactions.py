from sqlalchemy import exists, or_, select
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
