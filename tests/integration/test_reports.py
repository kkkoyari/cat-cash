"""Этап 5: вопросы, /report, /last, /family, /export, /settings, weekly_report, backup."""

import csv
import gzip
import io
import itertools
import shutil
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from aiogram.methods import SendDocument, SendMessage
from aiogram.types import Chat, User
from sqlalchemy import select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import SettingsCb
from catcash.config import Settings
from catcash.db.models import AlertRule, BudgetPeriod, Category, Space
from catcash.i18n import ru as texts
from catcash.llm.schemas import ParsedMessage
from catcash.scheduler import jobs
from catcash.services import budgets, context, records, spaces, timeutil
from catcash.services.spaces import SpaceDefaults
from tests.conftest import TEST_DATABASE_URL
from tests.fakes import FakeLLM, UpdateFactory, make_bot

NBSP = " "
HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
OTHER = User(id=222, is_bot=False, first_name="Вика", language_code="ru")
GROUP = Chat(id=-500, type="group", title="Семья")
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")
TZ = ZoneInfo("Europe/Moscow")


def local_noon(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, tzinfo=TZ).astimezone(UTC)


class Env:
    def __init__(self, sessionmaker, session):
        self.sessionmaker, self.session = sessionmaker, session
        self.llm = FakeLLM()
        self.settings = Settings(bot_token="42:TEST", database_url="unused")
        self.dp = build_dispatcher(sessionmaker, self.settings, self.llm)
        self.bot = make_bot()
        self.upd = UpdateFactory()
        self._ids = itertools.count(10_000)

    @property
    def sent(self):
        return self.bot.session.sent_texts()

    async def feed(self, update):
        await self.dp.feed_update(self.bot, update)

    async def onboard(self, tg: User = HUMAN) -> Space:
        async with self.sessionmaker() as s:
            user = await context.upsert_user(
                s, context.TelegramUser(tg.id, tg.first_name, None, "ru"), DEFAULTS
            )
            space, _ = await spaces.ensure_personal_space(s, user, DEFAULTS, datetime.now(UTC))
            await s.commit()
            return space

    async def add(self, space_id: int, tg: User, intent: str, amount, day: date, **kw):
        """Запись напрямую через сервис — с произвольной датой."""
        async with self.sessionmaker() as s:
            space = await s.get(Space, space_id)
            user = await context.upsert_user(
                s, context.TelegramUser(tg.id, tg.first_name, None, "ru"), DEFAULTS
            )
            catalog = await records.load_catalog(s, space)
            parsed = ParsedMessage(intent=intent, amount=Decimal(amount), date=day, **kw)
            await records.create_transaction(
                s, space, catalog, parsed, author_id=user.id, raw_text=kw.get("note") or "t",
                message_sent_at=local_noon(day), source_chat_id=1,
                source_message_id=next(self._ids), inbound_message_id=None,
                now=datetime.now(UTC),
            )  # fmt: skip
            await s.commit()


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


TODAY = timeutil.local_date(datetime.now(UTC), "Europe/Moscow")
LAST_MONTH_DAY = (TODAY.replace(day=1) - timedelta(days=1)).replace(day=10)
LAST_MONTH = texts.MONTHS_NOMINATIVE[LAST_MONTH_DAY.month - 1] + (
    f" {LAST_MONTH_DAY.year}" if LAST_MONTH_DAY.year != TODAY.year else ""
)
MONTH_RANGE = {
    "date_from": LAST_MONTH_DAY.replace(day=1).isoformat(),
    "date_to": (TODAY.replace(day=1) - timedelta(days=1)).isoformat(),
}


async def test_question_sum_matches_spec(env):
    space = await env.onboard()
    for amount in (1200, 1300):
        await env.add(space.id, HUMAN, "expense", amount, LAST_MONTH_DAY,
                      category="Транспорт", note="такси")  # fmt: skip
    await env.add(space.id, HUMAN, "expense", 999, LAST_MONTH_DAY, category="Транспорт",
                  note="автобус")  # fmt: skip
    await env.add(space.id, HUMAN, "expense", 500, TODAY, category="Транспорт", note="такси")

    q = "сколько я потратил на такси в прошлом месяце?"
    env.llm.answer(q, intent="question", query={
        "metric": "sum", "type": "EXPENSE", "category": "Транспорт", "text": "такси",
        **MONTH_RANGE,
    })  # fmt: skip
    await env.feed(env.upd.message(HUMAN, q))
    assert env.sent == [f"🚕 Транспорт («такси») за {LAST_MONTH}: 2{NBSP}500 RUB, 2 записи."]


async def test_question_list_count_and_empty(env):
    space = await env.onboard()
    await env.add(space.id, HUMAN, "income", 50000, TODAY, note="зарплата")
    env.llm.answer("доходы списком", intent="question",
                   query={"metric": "list", "type": "INCOME"})  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "доходы списком"))
    lines = env.sent[-1].splitlines()
    assert lines[0].startswith("💰 Доходы за ")
    assert lines[2] == f"• сегодня · 💰 Прочие доходы · 50{NBSP}000 RUB · «зарплата» — Герман"

    env.llm.answer("что на кино?", intent="question",
                   query={"metric": "count", "text": "кино"})  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "что на кино?"))
    assert env.sent[-1] == "За этот период ничего не нашёл"


async def test_invalid_query_retried_with_questions_model(env):
    await env.onboard()
    env.llm.answer("сколько вообще?", intent="question", query=None)
    await env.feed(env.upd.message(HUMAN, "сколько вообще?"))
    purposes = [call["purpose"] for call in env.llm.calls]
    assert purposes == ["parse", "questions"]
    assert env.sent == [texts.QUESTION_UNCLEAR]


async def test_report_command(env):
    space = await env.onboard()
    await env.add(space.id, HUMAN, "income", 50000, TODAY)
    await env.add(space.id, HUMAN, "expense", 30000, TODAY, category="Продукты")
    await env.add(space.id, HUMAN, "expense", 10000, TODAY, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "/report"))
    lines = env.sent[-1].splitlines()
    assert lines[1:] == [
        "",
        f"Доходы: 50{NBSP}000 RUB",
        f"💰 Прочие доходы — 50{NBSP}000 (100%)",
        "",
        f"Расходы: 40{NBSP}000 RUB",
        f"🛒 Продукты — 30{NBSP}000 (75%)",
        f"🚕 Транспорт — 10{NBSP}000 (25%)",
        "",
        f"Итог: +10{NBSP}000 RUB ✅",
    ]
    await env.feed(env.upd.message(HUMAN, "/report вчерашний"))
    assert env.sent[-1] == texts.PERIOD_HELP


async def test_last_sends_cards(env):
    space = await env.onboard()
    for amount in (100, 200, 300):
        await env.add(space.id, HUMAN, "expense", amount, TODAY, category="Дом")
    await env.feed(env.upd.message(HUMAN, "/last"))
    cards = env.bot.session.visible()
    assert [c.text.split(" · ")[0] for c in cards] == ["✅ 100 RUB", "✅ 200 RUB", "✅ 300 RUB"]
    assert all(c.reply_markup is not None for c in cards)


async def test_family_only_in_private_and_isolated(env):
    personal = await env.onboard()
    await env.add(personal.id, HUMAN, "expense", 777, TODAY, category="Дом", note="секрет")
    env.llm.answer("кино 900", intent="expense", amount=900, category="Развлечения")
    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    await env.feed(env.upd.message(HUMAN, "кино 900", chat=GROUP))

    await env.feed(env.upd.message(HUMAN, "/family", chat=GROUP))
    assert env.sent[-1] == texts.PRIVATE_ONLY
    await env.feed(env.upd.message(HUMAN, "/family"))
    family_text = env.sent[-1]
    assert family_text.startswith("👨‍👩‍👧 Семья")
    assert "900" in family_text and "777" not in family_text
    group_texts = [m.text for m in env.bot.session.of(SendMessage) if m.chat_id == GROUP.id]
    assert not any("777" in t or "секрет" in t for t in group_texts)

    await env.feed(env.upd.message(OTHER, "/family"))  # Вика не писала в группу
    assert env.sent[-1] == texts.NO_FAMILIES


async def test_export_csv_for_excel(env):
    space = await env.onboard()
    await env.add(space.id, HUMAN, "expense", "1200.5", TODAY, category="Транспорт",
                  note="такси; ночью")  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "/export"))
    [document] = env.bot.session.of(SendDocument)
    data = document.document.data
    assert data.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    assert rows[0] == [
        "date_local", "type", "category", "amount", "currency",
        "base_amount", "base_currency", "note", "author", "raw_text",
    ]  # fmt: skip
    assert rows[1][:9] == [
        TODAY.isoformat(), "расход", "Транспорт", "1200,50", "RUB", "1200,50", "RUB",
        "такси; ночью", "Герман",
    ]  # fmt: skip


async def test_settings_items(env):
    space = await env.onboard()
    cb = env.upd.callback

    await env.feed(cb(HUMAN, SettingsCb(action="tz_set", value="Asia/Tbilisi").pack()))
    await env.feed(cb(HUMAN, SettingsCb(action="msd_set", value="25").pack()))
    await env.feed(cb(HUMAN, SettingsCb(action="weekly").pack()))
    fresh = await env.session.get(Space, space.id, populate_existing=True)
    assert (fresh.timezone, fresh.month_start_day, fresh.weekly_report_enabled) == (
        "Asia/Tbilisi", 25, False,
    )  # fmt: skip

    # категории: добавить, переименовать, архивировать
    await env.feed(cb(HUMAN, SettingsCb(action="cat_add").pack()))
    await env.feed(env.upd.message(HUMAN, "🐱 Кот", reply_to_bot=env.bot.session.last_message_id))
    assert env.sent[-1] == texts.category_added("🐱 Кот")
    cat = await env.session.scalar(select(Category).where(Category.name == "Кот"))
    await env.feed(cb(HUMAN, SettingsCb(action="cat_ren_pick", value=str(cat.id)).pack()))
    await env.feed(env.upd.message(HUMAN, "Продукты", reply_to_bot=env.bot.session.last_message_id))
    assert env.sent[-1] == "Категория «Продукты» уже есть"
    await env.feed(env.upd.message(HUMAN, "Котик", reply_to_bot=env.bot.session.last_message_id))
    assert env.sent[-1] == texts.category_renamed("🐱 Котик")
    await env.feed(cb(HUMAN, SettingsCb(action="cat_arch_pick", value=str(cat.id)).pack()))
    other = await env.session.scalar(
        select(Category).where(Category.space_id == space.id, Category.is_default.is_(True))
    )
    await env.feed(cb(HUMAN, SettingsCb(action="cat_arch_pick", value=str(other.id)).pack()))
    assert env.sent[-1] == "Категорию «Другое» архивировать нельзя"
    # архивная категория не уходит в enum LLM
    env.llm.answer("котик 10", intent="expense", amount=10)
    await env.feed(env.upd.message(HUMAN, "котик 10"))
    enum = env.llm.calls[-1]["schema"]["properties"]["category"]["anyOf"][0]["enum"]
    assert "Котик" not in enum and "Продукты" in enum

    # пороги алертов
    await env.feed(cb(HUMAN, SettingsCb(action="alerts").pack()))
    await env.feed(env.upd.message(HUMAN, "50, 90", reply_to_bot=env.bot.session.last_message_id))
    assert env.sent[-1] == texts.alerts_set([50, 90])
    thresholds = await env.session.scalars(
        select(AlertRule.threshold_pct).where(AlertRule.space_id == space.id)
    )
    assert sorted(thresholds) == [50, 90]


async def test_month_start_change_applies_now(session):
    user = await context.upsert_user(
        session, context.TelegramUser(1, "Герман", None, "ru"), DEFAULTS
    )
    october = datetime(2026, 10, 10, 9, tzinfo=UTC)
    space, _ = await spaces.ensure_personal_space(session, user, DEFAULTS, october)
    await env_record(session, space, user, october)  # есть запись — начало периода не двигается
    current = await spaces.set_month_start_day(session, space, 15, october)
    # переходный период: начало прежнее (1 окт), конец — уже 15 окт (specs/v2 В3)
    assert (current.period_start, current.period_end) == (
        datetime(2026, 9, 30, 21, tzinfo=UTC), datetime(2026, 10, 14, 21, tzinfo=UTC),
    )  # fmt: skip

    roll = await budgets.roll_period(session, space, datetime(2026, 10, 14, 21, 5, tzinfo=UTC))
    assert (roll.opened.period_start, roll.opened.period_end) == (
        datetime(2026, 10, 14, 21, tzinfo=UTC), datetime(2026, 11, 14, 21, tzinfo=UTC),
    )  # fmt: skip
    starts = await session.scalars(select(BudgetPeriod.period_start).order_by(BudgetPeriod.id))
    assert len(set(starts.all())) == 2


async def test_timezone_change_on_empty_space_recomputes_whole_period(session):
    user = await context.upsert_user(
        session, context.TelegramUser(1, "Герман", None, "ru"), DEFAULTS
    )
    october = datetime(2026, 10, 10, 9, tzinfo=UTC)
    space, _ = await spaces.ensure_personal_space(session, user, DEFAULTS, october)
    current = await spaces.set_space_timezone(session, space, user, "Asia/Tbilisi", october)
    assert (current.period_start, current.period_end) == (
        datetime(2026, 9, 30, 20, tzinfo=UTC), datetime(2026, 10, 31, 20, tzinfo=UTC),
    )  # fmt: skip


async def env_record(session, space, user, at):
    catalog = await records.load_catalog(session, space)
    await records.create_transaction(
        session, space, catalog,
        ParsedMessage(intent="expense", amount=Decimal(100), category="Продукты"),
        author_id=user.id, raw_text="t", message_sent_at=at, source_chat_id=1,
        source_message_id=1, inbound_message_id=None, now=at,
    )  # fmt: skip


async def test_weekly_report_on_monday_once(env):
    space = await env.onboard()
    monday = TODAY - timedelta(days=TODAY.weekday())
    await env.add(space.id, HUMAN, "expense", 700, monday - timedelta(days=2), category="Дом")
    at = datetime(monday.year, monday.month, monday.day, 10, 30, tzinfo=TZ)

    await jobs.weekly_report(env.bot, env.sessionmaker, now=at - timedelta(hours=1))
    assert env.sent == []
    await jobs.weekly_report(env.bot, env.sessionmaker, now=at)
    await jobs.weekly_report(env.bot, env.sessionmaker, now=at + timedelta(minutes=10))
    [text] = env.sent
    assert text.startswith("🗓 Неделя с ")
    assert "Расходы: 700 RUB" in text and "Баланс: " in text


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="нет pg_dump")
async def test_backup_creates_dump_and_rotates(tmp_path, migrated_db):
    old = tmp_path / "catcash-20000101.sql.gz"
    old.write_bytes(b"old")
    fresh = tmp_path / f"catcash-{date.today() - timedelta(days=3):%Y%m%d}.sql.gz"
    fresh.write_bytes(b"recent")

    target = await jobs.backup(TEST_DATABASE_URL, "public", str(tmp_path), keep_days=14)
    assert target is not None and target.exists()
    with gzip.open(target, "rt") as dump:
        assert "CREATE TABLE public.transactions" in dump.read()
    assert not old.exists() and fresh.exists()


async def test_report_compares_with_previous_month(env):
    space = await env.onboard()
    await env.add(space.id, HUMAN, "expense", 1000, LAST_MONTH_DAY, category="Продукты")
    await env.add(space.id, HUMAN, "expense", 1500, TODAY, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "/report"))
    lines = env.sent[-1].splitlines()
    assert f"🛒 Продукты — 1{NBSP}500 (100%, +50%)" in lines
    assert lines[-1] == f"К прошлому месяцу: расходы +50% (1{NBSP}000 → 1{NBSP}500)"


async def test_settings_add_income_category(env):
    await env.onboard()
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="cat_add_income").pack()))
    await env.feed(
        env.upd.message(HUMAN, "🎓 Стипендия", reply_to_bot=env.bot.session.last_message_id)
    )
    category = await env.session.scalar(select(Category).where(Category.name == "Стипендия"))
    assert category.kind == "income"
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="cats").pack()))
    assert "Категории доходов:" in env.sent[-1] and "🎓 Стипендия" in env.sent[-1]
