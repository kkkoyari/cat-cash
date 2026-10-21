"""Жизненный цикл спейсов (SPEC 8.2)."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Space, User
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import budgets, timeutil

PERSONAL_SPACE_NAME = "Личный"

# (emoji, название, is_default) — стартовый справочник, SPEC 6
DEFAULT_CATEGORIES: list[tuple[str, str, bool]] = [
    ("🛒", "Продукты", False),
    ("🍽", "Кафе и рестораны", False),
    ("🏠", "Дом", False),
    ("🚕", "Транспорт", False),
    ("💊", "Здоровье", False),
    ("🎉", "Развлечения", False),
    ("📺", "Подписки", False),
    ("🎁", "Подарки", False),
    ("📦", "Другое", True),
]

DEFAULT_ALERT_THRESHOLDS = [80, 100]


@dataclass(frozen=True)
class SpaceDefaults:
    currency: str
    timezone: str


async def _init_space(session: AsyncSession, space: Space, now: datetime) -> None:
    await categories_repo.create_many(session, space.id, DEFAULT_CATEGORIES)
    await budgets_repo.create_alert_rules(session, space.id, DEFAULT_ALERT_THRESHOLDS)
    await budgets.ensure_open_period(session, space, now)


async def ensure_personal_space(
    session: AsyncSession, user: User, defaults: SpaceDefaults, now: datetime
) -> tuple[Space, bool]:
    """Личный спейс пользователя; второй элемент — создан ли он сейчас."""
    locked = await users_repo.lock_user(session, user.id)
    if locked.personal_space_id is not None:
        space = await spaces_repo.get(session, locked.personal_space_id)
        assert space is not None
        return space, False
    space = await spaces_repo.create_personal_space(
        session,
        owner_user_id=user.id,
        name=PERSONAL_SPACE_NAME,
        base_currency=defaults.currency,
        timezone=user.timezone,
    )
    await users_repo.set_personal_space(session, user.id, space.id)
    await spaces_repo.upsert_member(session, space.id, user.id, "owner")
    await _init_space(session, space, now)
    user.personal_space_id = space.id
    return space, True


async def family_defaults_for(
    session: AsyncSession, owner: User, defaults: SpaceDefaults
) -> SpaceDefaults:
    """Валюта и пояс нового семейного спейса — из личного спейса добавившего."""
    if owner.personal_space_id is not None:
        personal = await spaces_repo.get(session, owner.personal_space_id)
        if personal is not None:
            return SpaceDefaults(personal.base_currency, personal.timezone)
    return defaults


async def attach_family_space(
    session: AsyncSession,
    *,
    telegram_chat_id: int,
    title: str,
    owner: User,
    defaults: SpaceDefaults,
    now: datetime,
) -> tuple[Space, bool]:
    """Создаёт семейный спейс чата или возвращает из архива.

    Второй элемент — True, если спейс создан или реактивирован (нужно приветствие).
    """
    existing = await spaces_repo.get_by_chat_id(session, telegram_chat_id)
    if existing is not None:
        if existing.status == "active":
            return existing, False
        await spaces_repo.update_space(session, existing.id, status="active", name=title)
        await spaces_repo.upsert_member(session, existing.id, owner.id, "member")
        await budgets.ensure_open_period(session, existing, now)
        return existing, True

    family = await family_defaults_for(session, owner, defaults)
    space = await spaces_repo.insert_family_space(
        session,
        telegram_chat_id=telegram_chat_id,
        owner_user_id=owner.id,
        name=title,
        base_currency=family.currency,
        timezone=family.timezone,
    )
    if space is None:  # параллельный апдейт успел создать спейс
        space = await spaces_repo.get_by_chat_id(session, telegram_chat_id)
        assert space is not None
        return space, False
    await spaces_repo.upsert_member(session, space.id, owner.id, "owner")
    await _init_space(session, space, now)
    return space, True


async def archive_family_space(session: AsyncSession, telegram_chat_id: int) -> None:
    space = await spaces_repo.get_by_chat_id(session, telegram_chat_id)
    if space is not None and space.status != "archived":
        await spaces_repo.update_space(session, space.id, status="archived")


async def migrate_chat(session: AsyncSession, old_chat_id: int, new_chat_id: int) -> bool:
    """Группа стала супергруппой: переносим спейс на новый chat_id (идемпотентно)."""
    if await spaces_repo.get_by_chat_id(session, new_chat_id) is not None:
        return False
    return await spaces_repo.update_chat_id(session, old_chat_id, new_chat_id)


async def member_left(
    session: AsyncSession, telegram_chat_id: int, telegram_user_id: int, now: datetime
) -> None:
    space = await spaces_repo.get_by_chat_id(session, telegram_chat_id)
    user = await users_repo.get_by_telegram_id(session, telegram_user_id)
    if space is not None and user is not None:
        await spaces_repo.mark_member_left(session, space.id, user.id, now)


async def set_onboarding_currency(session: AsyncSession, space: Space, currency: str) -> bool:
    """Валюта при онбординге. Если записи уже есть — менять только через /settings."""
    if await transactions_repo.space_has_records(session, space.id):
        return False
    await spaces_repo.update_space(session, space.id, base_currency=currency)
    space.base_currency = currency
    return True


async def set_timezone(
    session: AsyncSession, user: User, space: Space, timezone: str, now: datetime
) -> None:
    """Пояс пользователя и его личного спейса. Для пустого спейса подравнивает открытый период."""
    if not timeutil.is_valid_timezone(timezone):
        raise ValueError(f"unknown timezone: {timezone}")
    await users_repo.set_timezone(session, user.id, timezone)
    user.timezone = timezone
    await spaces_repo.update_space(session, space.id, timezone=timezone)
    space.timezone = timezone
    await budgets.realign_open_period(session, space, now)


async def chat_id_of(session: AsyncSession, space: Space) -> int | None:
    """Чат спейса: группа семьи или личка владельца."""
    if space.telegram_chat_id is not None:
        return space.telegram_chat_id
    owner = await users_repo.get(session, space.owner_user_id)
    return owner.telegram_user_id if owner else None
