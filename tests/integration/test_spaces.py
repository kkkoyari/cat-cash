from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from catcash.db.models import AlertRule, BudgetDefault, BudgetLimit, BudgetPeriod, Category, Space
from catcash.repositories import budgets as budgets_repo
from catcash.services import budgets, context, spaces
from catcash.services.spaces import SpaceDefaults

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")


async def make_user(session, tg_id=1, name="Герман", lang="ru"):
    return await context.upsert_user(
        session, context.TelegramUser(tg_id, name, None, lang), DEFAULTS
    )


async def test_personal_space_created_once(session):
    user = await make_user(session)
    space, created = await spaces.ensure_personal_space(session, user, DEFAULTS, NOW)
    again, created_again = await spaces.ensure_personal_space(session, user, DEFAULTS, NOW)

    assert created and not created_again
    assert again.id == space.id
    assert (space.type, space.base_currency, space.timezone) == ("personal", "RUB", "Europe/Moscow")
    assert user.personal_space_id == space.id
    assert await session.scalar(select(func.count()).select_from(Space)) == 1

    cats = (
        await session.scalars(
            select(Category).where(Category.space_id == space.id).order_by(Category.sort_order)
        )
    ).all()
    assert cats[0].name == "Продукты"
    assert [c.kind for c in cats if not c.is_archived].count("expense") == 9
    # каталог (specs/v2 В9): 20 скрытых расходных
    assert sum(c.is_archived and c.default_key is not None for c in cats) == 20
    assert [c.name for c in cats if c.kind == "income"] == [
        "Зарплата", "Подработка", "Возвраты", "Проценты и кэшбэк", "Прочие доходы",
    ]  # fmt: skip
    assert [c.name for c in cats if c.is_default] == ["Другое", "Прочие доходы", "Инвестиции"]

    thresholds = await session.scalars(
        select(AlertRule.threshold_pct).where(AlertRule.space_id == space.id)
    )
    assert sorted(thresholds) == [80, 100]

    period = await budgets_repo.get_open_period(session, space.id)
    assert period is not None
    assert period.period_start == datetime(2026, 9, 30, 21, tzinfo=UTC)
    assert period.period_end == datetime(2026, 10, 31, 21, tzinfo=UTC)


async def test_user_timezone_guessed_from_language(session):
    user = await make_user(session, lang="ka")
    assert user.timezone == "Asia/Tbilisi"
    # повторный апдейт обновляет имя, но не пояс
    await spaces.set_timezone(
        session,
        user,
        (await spaces.ensure_personal_space(session, user, DEFAULTS, NOW))[0],
        "Asia/Yerevan",
        NOW,
    )
    again = await make_user(session, name="Гера", lang="ka")
    assert (again.first_name, again.timezone) == ("Гера", "Asia/Yerevan")


async def test_family_space_takes_defaults_from_owner_personal_space(session):
    owner = await make_user(session)
    personal, _ = await spaces.ensure_personal_space(session, owner, DEFAULTS, NOW)
    await spaces.set_onboarding_currency(session, personal, "GEL")
    await spaces.set_timezone(session, owner, personal, "Asia/Tbilisi", NOW)

    family, changed = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    assert changed
    assert (family.type, family.base_currency, family.timezone) == ("family", "GEL", "Asia/Tbilisi")
    assert (await context.require_member(session, owner.id, family.id)).role == "owner"

    _, changed_again = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    assert not changed_again


async def test_family_space_without_personal_uses_defaults(session):
    owner = await make_user(session)
    family, _ = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    assert (family.base_currency, family.timezone) == ("RUB", "Europe/Moscow")


async def test_archive_and_reactivate(session):
    owner = await make_user(session)
    family, _ = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    await spaces.archive_family_space(session, -100)
    await session.refresh(family)
    assert family.status == "archived"

    again, changed = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Новое имя", owner=owner, defaults=DEFAULTS, now=NOW
    )
    await session.refresh(again)
    assert changed and again.id == family.id
    assert (again.status, again.name) == ("active", "Новое имя")


async def test_migrate_chat_is_idempotent(session):
    owner = await make_user(session)
    family, _ = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    assert await spaces.migrate_chat(session, -100, -1001)
    assert not await spaces.migrate_chat(session, -100, -1001)
    await session.refresh(family)
    assert family.telegram_chat_id == -1001


async def test_member_left_and_isolation(session):
    owner = await make_user(session, tg_id=1)
    stranger = await make_user(session, tg_id=2, name="Чужой")
    family, _ = await spaces.attach_family_space(
        session, telegram_chat_id=-100, title="Семья", owner=owner, defaults=DEFAULTS, now=NOW
    )
    personal, _ = await spaces.ensure_personal_space(session, owner, DEFAULTS, NOW)

    with pytest.raises(context.NotAMemberError):
        await context.require_member(session, stranger.id, family.id)
    with pytest.raises(context.NotAMemberError):
        await context.require_member(session, stranger.id, personal.id)

    await spaces.member_left(session, -100, 1, NOW)
    with pytest.raises(context.NotAMemberError):
        await context.require_member(session, owner.id, family.id)


async def test_resolve_ignores_archived_and_channels(session):
    owner = await make_user(session)
    tg = context.TelegramUser(1, "Герман", None, "ru")
    kwargs = dict(tg_user=tg, chat_title="Семья", defaults=DEFAULTS, now=NOW)

    ctx = await context.resolve(session, chat_id=-100, chat_type="group", **kwargs)
    assert ctx is not None and ctx.space_created and ctx.user.id == owner.id
    await spaces.archive_family_space(session, -100)
    assert await context.resolve(session, chat_id=-100, chat_type="group", **kwargs) is None
    assert await context.resolve(session, chat_id=-5, chat_type="channel", **kwargs) is None


async def test_open_period_copies_template_and_is_unique(session):
    user = await make_user(session)
    space, _ = await spaces.ensure_personal_space(session, user, DEFAULTS, NOW)
    first = await budgets_repo.get_open_period(session, space.id)
    food = await session.scalar(
        select(Category).where(Category.space_id == space.id, Category.name == "Продукты")
    )
    session.add(BudgetDefault(space_id=space.id, category_id=food.id, amount=Decimal("40000")))
    await session.flush()

    # открытый период уже есть — шаблон к нему не применяется
    assert (await budgets.ensure_open_period(session, space, NOW)).id == first.id
    assert await session.scalar(select(func.count()).select_from(BudgetLimit)) == 0

    # новый период копирует шаблон
    first.status = "closed"
    await session.flush()
    nov = await budgets.ensure_open_period(session, space, datetime(2026, 11, 2, tzinfo=UTC))
    limits = await budgets_repo.list_limits(session, space.id, nov.id)
    assert [(lim.category_id, lim.amount) for lim in limits] == [(food.id, Decimal("40000.00"))]

    session.add(
        BudgetPeriod(
            space_id=space.id,
            period_start=datetime(2026, 12, 1, tzinfo=UTC),
            period_end=datetime(2027, 1, 1, tzinfo=UTC),
            status="open",
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_timezone_change_realigns_empty_period(session):
    user = await make_user(session)
    space, _ = await spaces.ensure_personal_space(session, user, DEFAULTS, NOW)
    await spaces.set_timezone(session, user, space, "Asia/Tbilisi", NOW)
    period = await budgets_repo.get_open_period(session, space.id)
    await session.refresh(period)
    assert period.period_start == datetime(2026, 9, 30, 20, tzinfo=UTC)
    assert user.timezone == space.timezone == "Asia/Tbilisi"
