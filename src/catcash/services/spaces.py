"""Жизненный цикл и настройки спейсов (SPEC 8.2, 8.10)."""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.db.models import BudgetPeriod, Category, Space, User
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories import users as users_repo
from catcash.services import budgets, currency, events, timeutil, topics

log = logging.getLogger(__name__)

# (ключ, emoji, is_default) — стартовый справочник (SPEC 6, 14.1); названия на языках — в i18n
# (CATEGORY_NAMES), по ключу они переводятся при смене языка спейса (SPEC 16).
DEFAULT_CATEGORIES: list[tuple[str, str, bool]] = [
    ("groceries", "🛒", False),
    ("cafes", "🍽", False),
    ("home", "🏠", False),
    ("transport", "🚕", False),
    ("health", "💊", False),
    ("entertainment", "🎉", False),
    ("subscriptions", "📺", False),
    ("gifts", "🎁", False),
    ("other", "📦", True),
]
# доходные — после расходных
DEFAULT_INCOME_CATEGORIES: list[tuple[str, str, bool]] = [
    ("salary", "💼", False),
    ("side_jobs", "💻", False),
    ("refunds", "↩", False),
    ("interest", "🏦", False),
    ("other_income", "💰", True),
]
INCOME_ORDER_START = 100
# фонды накоплений (specs/v2 В5) — после доходных; is_default — куда «отложил» без названия фонда
DEFAULT_SAVINGS_CATEGORIES: list[tuple[str, str, bool]] = [
    ("cushion", "🛟", False),
    ("savings", "🐷", False),
    ("investments", "📈", True),
]
SAVINGS_ORDER_START = 200
# каталог (specs/v2 В9): расходные категории, которые создаются архивом; бот предлагает их
# включить, когда трата явно про одну из них
CATALOG_CATEGORIES: list[tuple[str, str, bool]] = [
    ("pets", "🐾", False),
    ("kids", "👶", False),
    ("education", "📚", False),
    ("clothes", "👕", False),
    ("beauty", "💅", False),
    ("sport", "🏋", False),
    ("travel", "✈", False),
    ("telecom", "📱", False),
    ("utilities", "💡", False),
    ("rent", "🔑", False),
    ("car", "🚗", False),
    ("electronics", "💻", False),
    ("hobby", "🎮", False),
    ("charity", "❤", False),
    ("taxes", "🧾", False),
    ("loans", "💳", False),
    ("alcohol", "🍷", False),
    ("tobacco", "🚬", False),
    ("insurance", "🏥", False),
    ("courses", "🎓", False),
]
CATALOG_KEYS = frozenset(key for key, _, _ in CATALOG_CATEGORIES)
CATALOG_ORDER_START = 50

DEFAULT_ALERT_THRESHOLDS = [80, 100]


@dataclass(frozen=True)
class SpaceDefaults:
    currency: str
    timezone: str


def _starter(
    items: list[tuple[str, str, bool]], language: str
) -> list[categories_repo.NewCategory]:
    names = i18n.get(language).CATEGORY_NAMES
    return [
        categories_repo.NewCategory(emoji, names[key], is_default, key)
        for key, emoji, is_default in items
    ]


async def _init_space(session: AsyncSession, space: Space, now: datetime) -> None:
    await categories_repo.create_many(
        session, space.id, _starter(DEFAULT_CATEGORIES, space.language)
    )
    await categories_repo.create_many(
        session,
        space.id,
        _starter(DEFAULT_INCOME_CATEGORIES, space.language),
        kind="income",
        first_order=INCOME_ORDER_START,
    )
    await categories_repo.create_many(
        session,
        space.id,
        _starter(DEFAULT_SAVINGS_CATEGORIES, space.language),
        kind="savings",
        first_order=SAVINGS_ORDER_START,
    )
    await categories_repo.create_many(
        session,
        space.id,
        _starter(CATALOG_CATEGORIES, space.language),
        first_order=CATALOG_ORDER_START,
        archived=True,
    )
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
        name=i18n.get(locked.language).PERSONAL_SPACE_NAME,
        base_currency=await currency.guess_currency(
            session, locked.language_code, defaults.currency
        ),
        timezone=user.timezone,
        language=locked.language,
    )
    await users_repo.set_personal_space(session, user.id, space.id)
    await spaces_repo.upsert_member(session, space.id, user.id, "owner")
    await _init_space(session, space, now)
    user.personal_space_id = space.id
    await events.track(
        session, "personal_space_created", user_id=user.id, space_id=space.id,
        language=locked.language,
    )  # fmt: skip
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
        await events.track(
            session, "family_space_reactivated", user_id=owner.id, space_id=existing.id
        )
        return existing, True

    family = await family_defaults_for(session, owner, defaults)
    space = await spaces_repo.insert_family_space(
        session,
        telegram_chat_id=telegram_chat_id,
        owner_user_id=owner.id,
        name=title,
        base_currency=family.currency,
        timezone=family.timezone,
        language=owner.language,  # как валюта и пояс — от добавившего (SPEC 16)
    )
    if space is None:  # параллельный апдейт успел создать спейс
        space = await spaces_repo.get_by_chat_id(session, telegram_chat_id)
        assert space is not None
        return space, False
    await spaces_repo.upsert_member(session, space.id, owner.id, "owner")
    await _init_space(session, space, now)
    await events.track(
        session, "family_space_created", user_id=owner.id, space_id=space.id,
        language=space.language,
    )  # fmt: skip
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


def thread_of(space: Space) -> int | None:
    """message_thread_id для сообщений бота в чат спейса: рабочий топик группы (SPEC 14.2)."""
    return topics.send_thread(space.topic_id) if space.type == "family" else None


async def set_topic(session: AsyncSession, space: Space, topic_id: int | None) -> None:
    """Привязать рабочий топик (None — отвязать: в группе выключили топики)."""
    await spaces_repo.update_space(session, space.id, topic_id=topic_id)
    space.topic_id = topic_id


# --- настройки спейса (/settings, SPEC 8.10) ---

CATEGORY_NAME_MAX = 40


class SettingsInputError(ValueError):
    """Пользовательская ошибка ввода в /settings: код и значение, текст — i18n settings_error."""

    def __init__(self, code: str, value: object = None) -> None:
        super().__init__(code)
        self.code = code
        self.value = value


async def set_space_timezone(
    session: AsyncSession, space: Space, user: User, tz: str, now: datetime
) -> BudgetPeriod | None:
    """Пояс спейса — сразу: конец открытого периода пересчитывается. Для личного — и пояс
    владельца. Возвращает открытый период с новыми границами.
    """
    if not timeutil.is_valid_timezone(tz):
        raise SettingsInputError("timezone")
    await spaces_repo.update_space(session, space.id, timezone=tz)
    space.timezone = tz
    if space.type == "personal":
        await users_repo.set_timezone(session, user.id, tz)
    return await budgets.realign_open_period(session, space, now)


async def set_month_start_day(
    session: AsyncSession, space: Space, day: int, now: datetime
) -> BudgetPeriod | None:
    """День начала месяца — сразу: конец открытого периода пересчитывается."""
    if not 1 <= day <= 28:
        raise SettingsInputError("month_day")
    await spaces_repo.update_space(session, space.id, month_start_day=day)
    space.month_start_day = day
    return await budgets.realign_open_period(session, space, now)


REMINDER_TIMES = {"20": time(20), "21": time(21), "22": time(22)}  # значение кнопки — час


async def set_reminder(session: AsyncSession, space: Space, value: str) -> time | None:
    """Вечернее напоминание (specs/v2 В13): "off" или час из REMINDER_TIMES («:» в
    callback_data нельзя)."""
    at = REMINDER_TIMES.get(value)
    if at is None and value != "off":
        raise SettingsInputError("reminder", value)
    await spaces_repo.update_space(session, space.id, reminder_time=at)
    space.reminder_time = at
    return at


def reminder_label(space: Space) -> str | None:
    return space.reminder_time.strftime("%H:%M") if space.reminder_time else None


async def toggle_weekly_report(session: AsyncSession, space: Space) -> bool:
    enabled = not space.weekly_report_enabled
    await spaces_repo.update_space(session, space.id, weekly_report_enabled=enabled)
    space.weekly_report_enabled = enabled
    return enabled


def split_category_name(text: str) -> tuple[str, str]:
    """«🐱 Кот» → ("🐱", "Кот"): эмодзи — всё до первой буквы или цифры."""
    text = " ".join(text.split())
    index = next((i for i, ch in enumerate(text) if ch.isalnum()), len(text))
    emoji, name = text[:index].strip(), text[index:].strip()
    if not name or len(name) > CATEGORY_NAME_MAX:
        raise SettingsInputError("category_name", CATEGORY_NAME_MAX)
    return emoji, name


async def add_category(
    session: AsyncSession, space: Space, text: str, kind: str = "expense"
) -> Category:
    """Новая категория; такая же есть в архиве (или в каталоге) — она и включается."""
    emoji, name = split_category_name(text)
    archived = next(
        (
            c
            for c in await categories_repo.list_all(session, space.id)
            if c.is_archived and c.kind == kind and c.name.lower() == name.lower()
        ),
        None,
    )
    if archived is not None:
        return await enable_category(session, space, archived.id)
    if await categories_repo.name_taken(session, space.id, name):
        raise SettingsInputError("category_exists", name)
    return await categories_repo.create(session, space.id, name, emoji, kind)


SUGGEST_INTERVAL = timedelta(days=1)


async def catalog_hidden(session: AsyncSession, space: Space) -> list[Category]:
    """Скрытые категории каталога (specs/v2 В9), по порядку."""
    return [
        c
        for c in await categories_repo.list_all(session, space.id)
        if c.is_archived and c.kind == "expense" and c.default_key in CATALOG_KEYS
    ]


async def enable_category(session: AsyncSession, space: Space, category_id: int) -> Category:
    category = await categories_repo.get(session, space.id, category_id)
    if category is None:
        raise SettingsInputError("category_missing")
    if category.is_archived:
        await categories_repo.update_fields(
            session, space.id, category.id, is_archived=False, suggest_declined_at=None
        )
        await session.refresh(category)
    return category


async def take_suggestion(
    session: AsyncSession, space: Space, name: str, now: datetime
) -> Category | None:
    """Можно ли сейчас предложить включить категорию каталога name: её не отклоняли, и в
    спейсе не предлагали сутки. Да — отмечает время предложения и возвращает категорию."""
    category = next((c for c in await catalog_hidden(session, space) if c.name == name), None)
    if category is None or category.suggest_declined_at is not None:
        return None
    if (
        space.category_suggested_at is not None
        and now - space.category_suggested_at < SUGGEST_INTERVAL
    ):
        return None
    await spaces_repo.update_space(session, space.id, category_suggested_at=now)
    space.category_suggested_at = now
    return category


async def decline_suggestion(
    session: AsyncSession, space: Space, category_id: int, now: datetime
) -> None:
    await categories_repo.update_fields(session, space.id, category_id, suggest_declined_at=now)


async def rename_category(
    session: AsyncSession, space: Space, category_id: int, text: str
) -> Category:
    category = await categories_repo.get(session, space.id, category_id)
    if category is None or category.is_archived:
        raise SettingsInputError("category_missing")
    emoji, name = split_category_name(text)
    if await categories_repo.name_taken(session, space.id, name, except_id=category.id):
        raise SettingsInputError("category_exists", name)
    # переименованная стартовая категория — уже своя: при смене языка её не трогаем
    await categories_repo.update_fields(
        session, space.id, category.id, name=name, emoji=emoji or category.emoji, default_key=None
    )
    await session.refresh(category)
    return category


async def archive_category(session: AsyncSession, space: Space, category_id: int) -> Category:
    """Архивная категория не попадает в enum LLM; «Другое» архивировать нельзя."""
    category = await categories_repo.get(session, space.id, category_id)
    if category is None or category.is_archived:
        raise SettingsInputError("category_missing")
    if category.is_default:
        raise SettingsInputError("category_default", category.name)
    await categories_repo.update_fields(session, space.id, category.id, is_archived=True)
    await session.refresh(category)
    return category


def parse_thresholds(text: str) -> list[int]:
    """«80, 100» → [80, 100]; «нет» / «none» — без алертов."""
    if text.strip().lower() in ("нет", "выкл", "off", "0", "none", "no"):
        return []
    parts = [p for p in re.split(r"[\s,;]+", text.strip().rstrip("%")) if p]
    try:
        values = sorted({int(p.rstrip("%")) for p in parts})
    except ValueError:
        raise SettingsInputError("thresholds_format") from None
    if not values or any(not 1 <= v <= 200 for v in values):
        raise SettingsInputError("thresholds_range")
    return values


async def set_alert_thresholds(session: AsyncSession, space: Space, text: str) -> list[int]:
    values = parse_thresholds(text)
    await budgets_repo.replace_alert_rules(session, space.id, values)
    return values


# --- язык (SPEC 16) ---


@dataclass(frozen=True)
class LanguageChange:
    renamed: int  # стартовых категорий переведено
    kept: list[str]  # не переведены: новое название занято другой категорией


async def set_language(session: AsyncSession, space: Space, language: str) -> LanguageChange:
    """Язык спейса и перевод его стартовых категорий по default_key.

    Транзакции и бюджеты ссылаются на category_id и остаются на месте; свои категории
    пользователя (без ключа) не трогаем. Если новое название занято, категория остаётся
    со старым (названия уникальны без учёта регистра).
    """
    if language not in i18n.LANGUAGES:
        raise ValueError(f"unknown language: {language}")
    t = i18n.get(language)
    await spaces_repo.update_space(session, space.id, language=language)
    space.language = language
    if space.type == "personal" and space.name in {x.PERSONAL_SPACE_NAME for x in i18n.all_texts()}:
        await spaces_repo.update_space(session, space.id, name=t.PERSONAL_SPACE_NAME)
        space.name = t.PERSONAL_SPACE_NAME
    renamed, kept = 0, []
    for category in await categories_repo.list_all(session, space.id):
        name = t.CATEGORY_NAMES.get(category.default_key or "")
        if name is None or name == category.name:
            continue
        if await categories_repo.name_taken(session, space.id, name, except_id=category.id):
            kept.append(category.name)
            continue
        await categories_repo.update_fields(session, space.id, category.id, name=name)
        renamed += not category.is_archived  # скрытые категории каталога не считаем
    if kept:
        log.warning("categories not translated", extra={"space_id": space.id, "count": len(kept)})
    return LanguageChange(renamed, kept)


async def set_user_language(
    session: AsyncSession, user: User, space: Space | None, language: str
) -> LanguageChange | None:
    """Язык в личке: у пользователя и его личного спейса — всегда один."""
    await users_repo.set_language(session, user.id, language)
    user.language = language
    if space is not None and space.type == "personal":
        return await set_language(session, space, language)
    return None
