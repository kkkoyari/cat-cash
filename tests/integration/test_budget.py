"""Этап 4: бюджет, добавки, баланс, алерты, закрытие месяца (SPEC 6.1, 8.5, 8.7, 10, 12)."""

import itertools
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from aiogram.methods import SendMessage
from aiogram.types import User
from sqlalchemy import select, update

from catcash.bot import formatting
from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import AllocationCb, SettingsCb
from catcash.config import Settings
from catcash.db.models import (
    AlertEvent,
    BudgetAllocation,
    BudgetLimit,
    BudgetPeriod,
    Category,
    Space,
)
from catcash.i18n import ru as texts
from catcash.llm.schemas import ParsedMessage
from catcash.repositories import budgets as budgets_repo
from catcash.scheduler import jobs
from catcash.services import alerts, budgets, context, records, spaces
from catcash.services.spaces import SpaceDefaults
from tests.fakes import FakeLLM, UpdateFactory, make_bot

NBSP = " "
HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")


def msk(*args: int) -> datetime:
    """Местное время Москвы → UTC."""
    return datetime(*args, tzinfo=UTC) - timedelta(hours=3)


# --- сценарий SPEC 12 на сервисах, с фиксированной временной шкалой ---


class Ledger:
    def __init__(self, session, space, user, catalog):
        self.session, self.space, self.user, self.catalog = session, space, user, catalog
        self._ids = itertools.count(1)

    async def record(self, intent: str, amount: int, at: datetime, category=None, now=None):
        parsed = ParsedMessage(intent=intent, amount=Decimal(amount), category=category)
        if intent == "expense" and at.date() != (now or at).date():
            parsed = parsed.model_copy(update={"date": (at + timedelta(hours=3)).date()})
        return await records.create_transaction(
            self.session, self.space, self.catalog, parsed,
            author_id=self.user.id, raw_text="t", message_sent_at=now or at,
            source_chat_id=1, source_message_id=next(self._ids), inbound_message_id=None,
            now=now or at,
        )  # fmt: skip

    async def allocate(self, amount: int, category: str, now: datetime):
        parsed = ParsedMessage(intent="allocate", amount=Decimal(amount), category=category)
        return await records.create_allocation(
            self.session, self.space, self.catalog, parsed,
            author_id=self.user.id, raw_text="t", source_chat_id=1,
            source_message_id=next(self._ids), inbound_message_id=None, now=now,
        )  # fmt: skip

    async def balance(self) -> Decimal:
        return await budgets.balance(self.session, self.space.id)

    def category_id(self, name: str) -> int:
        return self.catalog.by_name(name).id


async def test_spec_12_scenario(session):
    user = await context.upsert_user(
        session, context.TelegramUser(1, "Герман", None, "ru"), DEFAULTS
    )
    space, _ = await spaces.ensure_personal_space(session, user, DEFAULTS, msk(2026, 10, 10))
    catalog = await records.load_catalog(session, space)
    book = Ledger(session, space, user, catalog)
    food, taxi = book.category_id("Продукты"), book.category_id("Транспорт")

    # доход
    await book.record("income", 100000, msk(2026, 10, 10, 12))
    assert await book.balance() == Decimal(100000)

    # закрытие октября: бюджета не было, трат не было
    roll = await budgets.roll_period(session, space, msk(2026, 11, 1, 0, 5))
    assert (roll.closed.budget_total, roll.closed.leftover, roll.next_budget) == (0, 0, 0)
    assert await budgets.roll_period(session, space, msk(2026, 11, 1, 1, 5)) is None  # идемпотентно
    november = roll.opened

    # шаблон задан 1 ноября — сразу действует в ноябре (specs/v2 В3)
    await budgets.replace_template(
        session, space, {food: Decimal(40000), taxi: Decimal(10000)}, msk(2026, 11, 1, 9)
    )
    limits = await budgets_repo.limits_by_category(session, space.id, november.id)
    assert limits == {food: Decimal("40000.00"), taxi: Decimal("10000.00")}

    # добавка увеличивает бюджет категории, но не меняет баланс (specs/v2 В4)
    allocation = await book.allocate(2000, "Продукты", msk(2026, 11, 5, 12))
    assert allocation.budget_period_id == november.id
    assert await book.balance() == Decimal(100000)
    budget, _ = await budgets.category_status(session, space, november, food)
    assert budget == Decimal(42000)

    # траты и алерты: 80% один раз, затем сразу 120% у транспорта
    await book.record("expense", 33600, msk(2026, 11, 6, 12), "Продукты")
    alert = await alerts.check(session, space, food, msk(2026, 11, 6, 12))
    assert (alert.threshold, alert.pct, alert.suggestion) == (80, 80, Decimal(5000))
    await book.record("expense", 1000, msk(2026, 11, 7, 12), "Продукты")
    assert await alerts.check(session, space, food, msk(2026, 11, 7, 12)) is None
    await book.record("expense", 12000, msk(2026, 11, 8, 12), "Транспорт")
    alert = await alerts.check(session, space, taxi, msk(2026, 11, 8, 12))
    assert (alert.threshold, alert.pct) == (100, 120)
    events = (await session.scalars(select(AlertEvent.threshold_pct))).all()
    assert sorted(events) == [80, 80, 100]
    # по плану осталось 7 400 в продуктах; перерасход транспорта план не уменьшает
    summary = await budgets.period_summary(session, space, november)
    assert summary.planned_left == Decimal(7400)
    assert await book.balance() == Decimal(53400)

    # закрытие ноября: бюджет 52 000, потрачено 46 600, остаток 5 400; баланс — только движения
    roll = await budgets.roll_period(session, space, msk(2026, 12, 1, 0, 5))
    assert (roll.closed.budget_total, roll.closed.spent_total) == (52000, 46600)
    assert roll.closed.leftover == Decimal(5400)
    assert roll.balance == await book.balance() == Decimal(53400)
    await session.refresh(november)
    assert (november.status, november.leftover_snapshot) == ("closed", Decimal("5400.00"))

    # перерасход в декабре: бюджет 50 000, потрачено 60 000; баланс уходит в минус
    await book.record("expense", 60000, msk(2026, 12, 5, 12), "Продукты")
    roll = await budgets.roll_period(session, space, msk(2027, 1, 1, 0, 5))
    assert roll.closed.leftover == Decimal(-10000)
    assert await book.balance() == Decimal(-6600)

    # трата задним числом в закрытый ноябрь сразу меняет баланс
    late = await book.record("expense", 1000, msk(2026, 11, 15, 12), "Продукты",
                             now=msk(2027, 1, 2, 12))  # fmt: skip
    assert late.spent_at == msk(2026, 11, 15, 12)
    assert await book.balance() == Decimal(-7600)

    # удаление траты возвращает баланс; удаление добавки его не меняет
    await records.soft_delete(session, space, late, user.id, msk(2027, 1, 2, 13))
    assert await book.balance() == Decimal(-6600)
    await records.delete_allocation(session, space, allocation, msk(2027, 1, 2, 14))
    assert await book.balance() == Decimal(-6600)


# --- через бота ---


class Env:
    def __init__(self, sessionmaker, session):
        self.sessionmaker, self.session = sessionmaker, session
        self.llm = FakeLLM()
        self.dp = build_dispatcher(
            sessionmaker, Settings(bot_token="42:TEST", database_url="unused"), self.llm
        )
        self.bot = make_bot()
        self.upd = UpdateFactory()

    @property
    def sent(self):
        return self.bot.session.sent_texts()

    async def feed(self, update):
        await self.dp.feed_update(self.bot, update)

    async def onboard(self) -> Space:
        async with self.sessionmaker() as s:
            user = await context.upsert_user(
                s, context.TelegramUser(HUMAN.id, HUMAN.first_name, None, "ru"), DEFAULTS
            )
            space, _ = await spaces.ensure_personal_space(s, user, DEFAULTS, datetime.now(UTC))
            await s.commit()
            return space

    async def set_limit(self, space: Space, category: str, amount: int) -> BudgetPeriod:
        async with self.sessionmaker() as s:
            period = await budgets_repo.get_open_period(s, space.id)
            cat = await s.scalar(
                select(Category).where(Category.space_id == space.id, Category.name == category)
            )
            s.add(BudgetLimit(budget_period_id=period.id, category_id=cat.id, amount=amount))
            await s.commit()
            return period


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def test_allocation_card_and_delete(env):
    space = await env.onboard()
    period = await env.set_limit(space, "Продукты", 40000)
    month = texts.MONTHS_NOMINATIVE[formatting.period_month(period, space.timezone) - 1]
    env.llm.answer("+50000", intent="income", amount=50000)
    env.llm.answer("+2000 еда", intent="allocate", amount=2000, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "+50000"))
    await env.feed(env.upd.message(HUMAN, "+2000 еда"))

    assert env.sent[-1].splitlines() == [
        f"➕ 2{NBSP}000 RUB → 🛒 Продукты на {month} — Герман",
        f"Бюджет категории: 42{NBSP}000 RUB · Баланс: 50{NBSP}000 RUB",
    ]
    allocation = await env.session.scalar(select(BudgetAllocation))
    assert allocation.bot_message_id is not None

    await env.feed(env.upd.callback(HUMAN, AllocationCb(action="del", id=allocation.id).pack()))
    assert env.sent[-1] == texts.allocation_deleted("Герман")
    await env.session.refresh(allocation)
    assert allocation.deleted_at is not None


async def test_allocation_correction_by_reply(env):
    space = await env.onboard()
    await env.set_limit(space, "Продукты", 40000)
    env.llm.answer("+2000 еда", intent="allocate", amount=2000, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "+2000 еда"))
    allocation = await env.session.scalar(select(BudgetAllocation))
    env.llm.answer("не 2000, а 3000", intent="allocate", amount=3000, category="Продукты")
    await env.feed(
        env.upd.message(HUMAN, "не 2000, а 3000", reply_to_bot=allocation.bot_message_id)
    )
    await env.session.refresh(allocation)
    assert allocation.base_amount == Decimal("3000.00")
    assert f"Бюджет категории: 43{NBSP}000 RUB" in env.sent[-1]
    # доходов нет: баланс 0, а по плану ещё 43 000 (specs/v2 В4)
    assert f"⚠ Бюджет больше баланса на 43{NBSP}000 RUB" in env.sent[-1]


async def test_alerts_sent_once_per_threshold(env):
    space = await env.onboard()
    await env.set_limit(space, "Продукты", 1000)
    for text, amount in (("продукты 850", 850), ("продукты 50", 50), ("продукты 200", 200)):
        env.llm.answer(text, intent="expense", amount=amount, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "продукты 850"))
    assert env.sent[-1].startswith(f"⚠ 🛒 Продукты: потрачено 850 из 1{NBSP}000 RUB (85%).")
    await env.feed(env.upd.message(HUMAN, "продукты 50"))
    assert env.sent[-1].startswith("✅ 50 RUB")  # 90% — новых порогов нет
    await env.feed(env.upd.message(HUMAN, "продукты 200"))
    assert env.sent[-1].startswith("🔴 Лимит превышен: 🛒 Продукты: потрачено 1")
    alerts_sent = [t for t in env.sent if t.startswith(("⚠ 🛒", "🔴"))]
    assert len(alerts_sent) == 2


async def test_budget_template_via_settings(env):
    space = await env.onboard()
    await env.feed(env.upd.message(HUMAN, "/settings"))
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="budget").pack()))
    assert env.sent[-1] == texts.TEMPLATE_PROMPT
    prompt_id = env.bot.session.last_message_id
    # обычное сообщение, пока бот ждёт шаблон, — не шаблон, а запись (ввод только ответом)
    env.llm.answer("продукты 1700", intent="expense", amount=1700, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "продукты 1700"))
    assert env.sent[-1].startswith("✅ 1")
    assert await budgets_repo.list_defaults(env.session, space.id) == {}

    text = "Продукты 40000\nТранспорт 10 000\nКосмос 5"
    await env.feed(env.upd.message(HUMAN, text, reply_to_bot=prompt_id))
    reply = env.sent[-1].splitlines()
    assert reply[0] == texts.TEMPLATE_HEAD
    assert f"Итого: 50{NBSP}000 RUB" in reply
    assert reply[-1] == "• Космос 5"
    assert len(env.llm.calls) == 1  # шаблон не ушёл в разбор трат
    defaults = await budgets_repo.list_defaults(env.session, space.id)
    assert sorted(defaults.values()) == [Decimal("10000.00"), Decimal("40000.00")]
    # шаблон сразу действует в текущем месяце (specs/v2 В3)
    period = await budgets_repo.get_open_period(env.session, space.id)
    limits = await budgets_repo.limits_by_category(env.session, space.id, period.id)
    assert sorted(limits.values()) == [Decimal("10000.00"), Decimal("40000.00")]


async def test_budget_command(env):
    space = await env.onboard()
    await env.set_limit(space, "Продукты", 40000)
    env.llm.answer("продукты 10000", intent="expense", amount=10000, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "продукты 10000"))
    await env.feed(env.upd.message(HUMAN, "/budget"))
    lines = env.sent[-1].splitlines()
    assert lines[0].startswith("📊 Бюджет ")
    assert lines[1] == f"Потрачено 10{NBSP}000 из 40{NBSP}000 RUB · 25%"
    # с третьего дня месяца к строке добавляется прогноз «📈 ~…» — от даты прогона не зависим
    assert lines[4].startswith(f"🛒 Продукты — 10{NBSP}000 из 40{NBSP}000")
    assert lines[5] == "▓▓░░░░░░░░ 25%"
    # по плану ещё 30 000, а баланс −10 000 (specs/v2 В4)
    assert f"💰 Баланс −10{NBSP}000 RUB — на план не хватает 40{NBSP}000 RUB ⚠" in lines
    raw = env.bot.session.of(SendMessage)[-1]
    assert raw.parse_mode == "HTML" and "<b>Продукты</b>" in raw.text
    [[button]] = env.bot.session.last_markup().inline_keyboard
    assert button.text == texts.BTN_RECONCILE


async def test_period_roll_job_sends_summary_once(env, session):
    space = await env.onboard()
    food = await session.scalar(
        select(Category).where(Category.space_id == space.id, Category.name == "Продукты")
    )
    await budgets.replace_template(session, space, {food.id: Decimal(30000)}, datetime.now(UTC))
    # открытый период «закончился» час назад
    await session.execute(
        update(BudgetPeriod)
        .where(BudgetPeriod.space_id == space.id)
        .values(
            period_start=datetime.now(UTC) - timedelta(days=31),
            period_end=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await session.commit()

    await jobs.period_roll(env.bot, env.sessionmaker)
    await jobs.period_roll(env.bot, env.sessionmaker)
    summaries = [m for m in env.bot.session.of(SendMessage) if m.text.startswith("📊 <b>Итог")]
    assert len(summaries) == 1 and summaries[0].chat_id == HUMAN.id
    assert summaries[0].text.splitlines()[-1].endswith(f"30{NBSP}000 RUB (по шаблону).")

    periods = (
        await session.scalars(
            select(BudgetPeriod)
            .where(BudgetPeriod.space_id == space.id)
            .order_by(BudgetPeriod.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert [p.status for p in periods] == ["closed", "open"]
    limits = await budgets_repo.limits_by_category(session, space.id, periods[1].id)
    assert limits == {food.id: Decimal("30000.00")}


async def test_edited_message_switches_allocation_and_expense(env):
    space = await env.onboard()
    await env.set_limit(space, "Продукты", 40000)
    env.llm.answer("+2000 еда", intent="allocate", amount=2000, category="Продукты")
    update = env.upd.message(HUMAN, "+2000 еда")
    await env.feed(update)
    env.llm.answer("еда 2000", intent="expense", amount=2000, category="Продукты")
    await env.feed(env.upd.edited(HUMAN, update.message.message_id, "еда 2000"))

    allocation = await env.session.scalar(
        select(BudgetAllocation).execution_options(populate_existing=True)
    )
    assert allocation.deleted_at is not None
    assert texts.allocation_deleted("Герман") in env.sent
    assert any(t.startswith(f"✅ 2{NBSP}000 RUB · 🛒 Продукты") for t in env.sent)


async def test_pace_alert_once_per_period(env, session):
    space = await env.onboard()
    period = await env.set_limit(space, "Продукты", 1000)
    # период идёт десятый день из 31
    now = datetime.now(UTC)
    await session.execute(
        update(BudgetPeriod)
        .where(BudgetPeriod.id == period.id)
        .values(period_start=now - timedelta(days=9, hours=1), period_end=now + timedelta(days=21))
    )
    await session.commit()
    env.llm.answer("продукты 400", intent="expense", amount=400, category="Продукты")
    env.llm.answer("продукты 10", intent="expense", amount=10, category="Продукты")

    await env.feed(env.upd.message(HUMAN, "продукты 400"))
    assert env.sent[-1].startswith("📈 🛒 Продукты: при текущем темпе к концу месяца выйдет ~1")
    await env.feed(env.upd.message(HUMAN, "продукты 10"))
    assert env.sent[-1].startswith("✅ 10 RUB")
    events = (await session.scalars(select(AlertEvent.threshold_pct))).all()
    assert events == [0]
