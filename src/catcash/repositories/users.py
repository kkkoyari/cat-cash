from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import User


async def upsert_user(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    first_name: str,
    username: str | None,
    language_code: str | None,
    timezone: str,
    language: str,
) -> User:
    """Создаёт пользователя или обновляет имя, username и language_code Telegram.

    Пояс и язык бота (language) — только при создании: дальше их меняет сам пользователь.
    """
    stmt = (
        insert(User)
        .values(
            telegram_user_id=telegram_user_id,
            first_name=first_name,
            username=username,
            language_code=language_code,
            timezone=timezone,
            language=language,
        )
        .on_conflict_do_update(
            index_elements=[User.telegram_user_id],
            set_={"first_name": first_name, "username": username, "language_code": language_code},
        )
        .returning(User)
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one()


async def get_by_telegram_id(session: AsyncSession, telegram_user_id: int) -> User | None:
    stmt = select(User).where(User.telegram_user_id == telegram_user_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def lock_user(session: AsyncSession, user_id: int) -> User:
    """SELECT ... FOR UPDATE — сериализует создание личного спейса при повторном /start."""
    stmt = (
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one()


async def set_personal_space(session: AsyncSession, user_id: int, space_id: int) -> None:
    await session.execute(update(User).where(User.id == user_id).values(personal_space_id=space_id))


async def set_timezone(session: AsyncSession, user_id: int, timezone: str) -> None:
    await session.execute(update(User).where(User.id == user_id).values(timezone=timezone))


async def set_language(session: AsyncSession, user_id: int, language: str) -> None:
    await session.execute(update(User).where(User.id == user_id).values(language=language))


async def get(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


async def set_menu_language(session: AsyncSession, user_id: int, language: str | None) -> None:
    await session.execute(update(User).where(User.id == user_id).values(menu_language=language))
