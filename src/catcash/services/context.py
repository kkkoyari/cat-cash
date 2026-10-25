"""Резолв пользователя, спейса и членства для входящего апдейта (SPEC 8.1, 8.11)."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.db.models import Space, SpaceMember, User
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import users as users_repo
from catcash.services import spaces, timeutil
from catcash.services.spaces import SpaceDefaults


class NotAMemberError(Exception):
    pass


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str
    username: str | None
    language_code: str | None


@dataclass
class Context:
    user: User
    space: Space | None  # None — личка без личного спейса (нужен онбординг)
    space_created: bool = False  # семейный спейс создан этим апдейтом


async def upsert_user(session: AsyncSession, tg: TelegramUser, defaults: SpaceDefaults) -> User:
    return await users_repo.upsert_user(
        session,
        telegram_user_id=tg.id,
        first_name=tg.first_name,
        username=tg.username,
        language_code=tg.language_code,
        timezone=timeutil.guess_timezone(tg.language_code, defaults.timezone),
        language=i18n.detect(tg.language_code),  # только для нового пользователя (SPEC 16)
    )


async def resolve(
    session: AsyncSession,
    *,
    tg_user: TelegramUser,
    chat_id: int,
    chat_type: str,
    chat_title: str | None,
    defaults: SpaceDefaults,
    now: datetime,
) -> Context | None:
    """None — апдейт нужно игнорировать (канал, архивный спейс)."""
    if chat_type not in ("private", "group", "supergroup"):
        return None
    user = await upsert_user(session, tg_user, defaults)

    if chat_type == "private":
        space = (
            await spaces_repo.get(session, user.personal_space_id)
            if user.personal_space_id is not None
            else None
        )
        return Context(user=user, space=space)

    space = await spaces_repo.get_by_chat_id(session, chat_id)
    created = False
    if space is None:  # бота добавили до запуска — создаём спейс по первому сообщению
        space, created = await spaces.attach_family_space(
            session,
            telegram_chat_id=chat_id,
            title=chat_title or i18n.get(user.language).FAMILY_SPACE_NAME,
            owner=user,
            defaults=defaults,
            now=now,
        )
    if space.status == "archived":
        return None
    await spaces_repo.upsert_member(session, space.id, user.id, "member")
    return Context(user=user, space=space, space_created=created)


async def require_member(session: AsyncSession, user_id: int, space_id: int) -> SpaceMember:
    member = await spaces_repo.get_active_member(session, space_id, user_id)
    if member is None:
        raise NotAMemberError
    return member
