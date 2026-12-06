from typing import NamedTuple

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Category


class NewCategory(NamedTuple):
    emoji: str
    name: str
    is_default: bool
    default_key: str | None = None  # у стартовых категорий (SPEC 16)


async def create_many(
    session: AsyncSession,
    space_id: int,
    items: list[NewCategory],
    kind: str = "expense",
    first_order: int = 0,
    archived: bool = False,
) -> None:
    """items — в порядке сортировки."""
    if not items:
        return
    rows = [
        {
            "space_id": space_id,
            "emoji": item.emoji,
            "name": item.name,
            "is_default": item.is_default,
            "default_key": item.default_key,
            "kind": kind,
            "sort_order": first_order + index,
            "is_archived": archived,
        }
        for index, item in enumerate(items)
    ]
    await session.execute(insert(Category), rows)


async def list_active(
    session: AsyncSession, space_id: int, kind: str | None = None
) -> list[Category]:
    """Неархивные категории; kind — только расходные или только доходные."""
    stmt = (
        select(Category)
        .where(Category.space_id == space_id, Category.is_archived.is_(False))
        .order_by(Category.sort_order, Category.id)
    )
    if kind is not None:
        stmt = stmt.where(Category.kind == kind)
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


async def create(
    session: AsyncSession, space_id: int, name: str, emoji: str, kind: str = "expense"
) -> Category:
    sort_order = (
        await session.execute(
            select(func.coalesce(func.max(Category.sort_order), 0)).where(
                Category.space_id == space_id,
                Category.kind == kind,
                Category.is_default.is_(False),
            )
        )
    ).scalar_one() + 1
    category = Category(space_id=space_id, name=name, emoji=emoji, sort_order=sort_order, kind=kind)
    session.add(category)
    await session.flush()
    return category


async def name_taken(
    session: AsyncSession, space_id: int, name: str, except_id: int | None = None
) -> bool:
    stmt = select(Category.id).where(
        Category.space_id == space_id, func.lower(Category.name) == name.lower()
    )
    if except_id is not None:
        stmt = stmt.where(Category.id != except_id)
    return (await session.execute(stmt)).first() is not None


async def update_fields(session: AsyncSession, space_id: int, category_id: int, **values) -> None:
    await session.execute(
        update(Category)
        .where(Category.space_id == space_id, Category.id == category_id)
        .values(**values)
        .execution_options(synchronize_session="fetch")
    )
