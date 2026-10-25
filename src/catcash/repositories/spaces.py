from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Space, SpaceMember, User


async def create_personal_space(
    session: AsyncSession,
    *,
    owner_user_id: int,
    name: str,
    base_currency: str,
    timezone: str,
    language: str,
) -> Space:
    space = Space(
        type="personal",
        name=name,
        owner_user_id=owner_user_id,
        base_currency=base_currency,
        timezone=timezone,
        language=language,
    )
    session.add(space)
    await session.flush()
    return space


async def insert_family_space(
    session: AsyncSession,
    *,
    telegram_chat_id: int,
    owner_user_id: int,
    name: str,
    base_currency: str,
    timezone: str,
    language: str,
) -> Space | None:
    """Вставляет семейный спейс; None, если спейс для этого чата уже есть."""
    stmt = (
        insert(Space)
        .values(
            type="family",
            name=name,
            telegram_chat_id=telegram_chat_id,
            owner_user_id=owner_user_id,
            base_currency=base_currency,
            timezone=timezone,
            language=language,
        )
        .on_conflict_do_nothing(index_elements=[Space.telegram_chat_id])
        .returning(Space)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get(session: AsyncSession, space_id: int) -> Space | None:
    return await session.get(Space, space_id)


async def get_by_chat_id(session: AsyncSession, telegram_chat_id: int) -> Space | None:
    stmt = select(Space).where(Space.telegram_chat_id == telegram_chat_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def update_space(session: AsyncSession, space_id: int, **values: object) -> None:
    await session.execute(
        update(Space)
        .where(Space.id == space_id)
        .values(**values)
        .execution_options(synchronize_session="fetch")
    )


async def update_chat_id(session: AsyncSession, old_chat_id: int, new_chat_id: int) -> bool:
    result = await session.execute(
        update(Space)
        .where(Space.telegram_chat_id == old_chat_id)
        .values(telegram_chat_id=new_chat_id)
        .execution_options(synchronize_session="fetch")
    )
    return result.rowcount > 0  # type: ignore[attr-defined]


async def upsert_member(session: AsyncSession, space_id: int, user_id: int, role: str) -> None:
    """Добавляет участника или возвращает вышедшего; существующую роль не понижает."""
    stmt = (
        insert(SpaceMember)
        .values(space_id=space_id, user_id=user_id, role=role)
        .on_conflict_do_update(
            index_elements=[SpaceMember.space_id, SpaceMember.user_id],
            set_={"left_at": None},
        )
    )
    await session.execute(stmt)


async def get_active_member(
    session: AsyncSession, space_id: int, user_id: int
) -> SpaceMember | None:
    stmt = select(SpaceMember).where(
        SpaceMember.space_id == space_id,
        SpaceMember.user_id == user_id,
        SpaceMember.left_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def mark_member_left(
    session: AsyncSession, space_id: int, user_id: int, left_at: datetime
) -> None:
    await session.execute(
        update(SpaceMember)
        .where(
            SpaceMember.space_id == space_id,
            SpaceMember.user_id == user_id,
            SpaceMember.left_at.is_(None),
        )
        .values(left_at=left_at)
    )


async def list_active_member_names(session: AsyncSession, space_id: int) -> list[str]:
    stmt = (
        select(User.first_name)
        .join(SpaceMember, SpaceMember.user_id == User.id)
        .where(SpaceMember.space_id == space_id, SpaceMember.left_at.is_(None))
        .order_by(SpaceMember.joined_at, User.id)
    )
    return list((await session.execute(stmt)).scalars())


async def set_input_currency(
    session: AsyncSession, space_id: int, user_id: int, code: str | None
) -> None:
    await session.execute(
        update(SpaceMember)
        .where(SpaceMember.space_id == space_id, SpaceMember.user_id == user_id)
        .values(input_currency=code)
    )


async def list_active(session: AsyncSession) -> list[Space]:
    """Задачи планировщика: все активные спейсы; дальше работа идёт с каждым по его space_id."""
    stmt = select(Space).where(Space.status == "active").order_by(Space.id)
    return list((await session.execute(stmt)).scalars())


async def list_active_members(session: AsyncSession, space_id: int) -> list[User]:
    stmt = (
        select(User)
        .join(SpaceMember, SpaceMember.user_id == User.id)
        .where(SpaceMember.space_id == space_id, SpaceMember.left_at.is_(None))
        .order_by(SpaceMember.joined_at, User.id)
    )
    return list((await session.execute(stmt)).scalars())


async def list_families_of(session: AsyncSession, user_id: int) -> list[Space]:
    """Активные семейные спейсы, где пользователь — активный участник (SPEC 8.9, /family)."""
    stmt = (
        select(Space)
        .join(SpaceMember, SpaceMember.space_id == Space.id)
        .where(
            SpaceMember.user_id == user_id,
            SpaceMember.left_at.is_(None),
            Space.type == "family",
            Space.status == "active",
        )
        .order_by(Space.id)
    )
    return list((await session.execute(stmt)).scalars())
