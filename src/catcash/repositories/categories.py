from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Category


async def create_many(
    session: AsyncSession, space_id: int, items: list[tuple[str, str, bool]]
) -> None:
    """items: (emoji, name, is_default) в порядке сортировки."""
    if not items:
        return
    rows = [
        {
            "space_id": space_id,
            "emoji": emoji,
            "name": name,
            "is_default": is_default,
            "sort_order": index,
        }
        for index, (emoji, name, is_default) in enumerate(items)
    ]
    await session.execute(insert(Category), rows)


async def list_active(session: AsyncSession, space_id: int) -> list[Category]:
    stmt = (
        select(Category)
        .where(Category.space_id == space_id, Category.is_archived.is_(False))
        .order_by(Category.sort_order, Category.id)
    )
    return list((await session.execute(stmt)).scalars())


async def get(session: AsyncSession, space_id: int, category_id: int) -> Category | None:
    stmt = select(Category).where(Category.space_id == space_id, Category.id == category_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_all(session: AsyncSession, space_id: int) -> list[Category]:
    """Включая архивные: у старых записей и лимитов категория могла уйти в архив."""
    stmt = (
        select(Category)
        .where(Category.space_id == space_id)
        .order_by(Category.sort_order, Category.id)
    )
    return list((await session.execute(stmt)).scalars())
