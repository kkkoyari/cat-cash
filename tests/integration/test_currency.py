"""Этап 3: курсы, конвертация, /currency, смена базовой валюты (SPEC 8.4, 8.9, 8.10, 9)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from aiogram.types import User
from sqlalchemy import select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import SettingsCb
from catcash.config import Settings
from catcash.db.models import CurrencyRate, Space, SpaceMember, Transaction
from catcash.i18n import ru as texts
from catcash.scheduler import jobs
from catcash.services import context, currency, spaces, timeutil
from catcash.services.spaces import SpaceDefaults
from tests.fakes import FakeLLM, FakeRates, UpdateFactory, make_bot

NBSP = " "
HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")
TODAY = timeutil.local_date(datetime.now(UTC), "Europe/Moscow")


async def load_rates(sessionmaker, day: date, **rates) -> None:
    values = {"USD": Decimal(1), "RUB": Decimal("82.5"), "GEL": Decimal("2.5")}
    values |= {k: Decimal(str(v)) for k, v in rates.items()}
    async with sessionmaker() as s:
        await currency.refresh_rates(s, FakeRates(day, values))
        await s.commit()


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

    async def txs(self) -> list[Transaction]:
        result = await self.session.scalars(
            select(Transaction).order_by(Transaction.id).execution_options(populate_existing=True)
        )
        return list(result)

    async def space(self, space_id: int) -> Space:
        return await self.session.get(Space, space_id, populate_existing=True)


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def test_rates_cross_rate_and_date_lookup(sessionmaker, session):
    await load_rates(sessionmaker, date(2026, 10, 1), RUB="80", GEL="2.5")
    await load_rates(sessionmaker, date(2026, 10, 20), RUB="82.5", GEL="2.5", KZT="450")

    assert await currency.supported_currencies(session) == {"USD", "RUB", "GEL", "KZT"}
    # 1 GEL = 82.5 / 2.5 RUB на 20 октября, 80 / 2.5 — на начало месяца
    assert await currency.cross_rate(session, "GEL", "RUB", date(2026, 10, 21)) == Decimal("33")
    assert await currency.cross_rate(session, "GEL", "RUB", date(2026, 10, 5)) == Decimal("32")
    # дата раньше первой загрузки — берём самый ранний курс
    assert await currency.cross_rate(session, "GEL", "RUB", date(2026, 1, 1)) == Decimal("32")
    with pytest.raises(currency.UnsupportedCurrencyError):
        await currency.cross_rate(session, "AMD", "RUB", date(2026, 10, 21))


async def test_fx_refresh_job_only_if_missing(sessionmaker, session):
    provider = FakeRates(datetime.now(UTC).date())
    await jobs.fx_refresh(sessionmaker, provider, only_if_missing=True)
    await jobs.fx_refresh(sessionmaker, provider, only_if_missing=True)
    assert provider.calls == 1
    await jobs.fx_refresh(sessionmaker, provider)  # плановый запуск грузит всегда
    assert provider.calls == 2
    rows = (await session.scalars(select(CurrencyRate))).all()
    assert len(rows) == len(provider.rates)


async def test_fx_refresh_failure_is_logged_not_raised(sessionmaker):
    class Broken:
        source = "broken"

        async def fetch_latest(self):
            raise RuntimeError("down")

    await jobs.fx_refresh(sessionmaker, Broken())


async def test_foreign_expense_converted_on_card(env):
    await env.onboard()
    await load_rates(env.sessionmaker, TODAY)
    env.llm.answer("50 лари хинкали", intent="expense", amount=50, currency="GEL",
                   category="Кафе и рестораны", note="хинкали")  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "50 лари хинкали"))

    [tx] = await env.txs()
    assert (tx.original_currency, tx.exchange_rate, tx.base_amount, tx.rate_date) == (
        "GEL", Decimal("33.00000000"), Decimal("1650.00"), TODAY,
    )  # fmt: skip
    assert env.sent[-1].splitlines() == [
        "✅ 50 GEL · 🍽 Кафе и рестораны · «хинкали»",
        f"≈ 1{NBSP}650 RUB",
        "сегодня — Герман",
    ]


async def test_backdated_expense_uses_rate_of_its_date(env):
    await env.onboard()
    day = TODAY - timedelta(days=3)
    await load_rates(env.sessionmaker, day, GEL="2.5")
    await load_rates(env.sessionmaker, TODAY, GEL="2.75")
    text = f"хинкали 50 лари {day:%d.%m}"
    env.llm.answer(text, intent="expense", amount=50, currency="GEL", date=day.isoformat())
    await env.feed(env.upd.message(HUMAN, text))
    [tx] = await env.txs()
    assert (tx.rate_date, tx.exchange_rate) == (day, Decimal("33.00000000"))


async def test_unknown_currency_asks_again(env):
    await env.onboard()
    await load_rates(env.sessionmaker, TODAY)
    env.llm.answer("100 тугриков", intent="expense", amount=100, currency="MNT")
    await env.feed(env.upd.message(HUMAN, "100 тугриков"))
    assert env.sent == ["Не знаю валюту MNT"]
    assert await env.txs() == []


async def test_input_currency_command(env):
    space = await env.onboard()
    await load_rates(env.sessionmaker, TODAY)

    await env.feed(env.upd.message(HUMAN, "/currency gel"))
    assert env.sent[-1] == texts.input_currency_set("GEL")
    member = await env.session.scalar(
        select(SpaceMember)
        .where(SpaceMember.space_id == space.id)
        .execution_options(populate_existing=True)
    )
    assert member.input_currency == "GEL"

    env.llm.answer("такси 20", intent="expense", amount=20, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 20"))
    env.llm.answer("кофе 300 руб", intent="expense", amount=300, currency="RUB")
    await env.feed(env.upd.message(HUMAN, "кофе 300 руб"))
    taxi, coffee = await env.txs()
    assert (taxi.original_currency, taxi.base_amount) == ("GEL", Decimal("660.00"))
    assert (coffee.original_currency, coffee.base_amount) == ("RUB", Decimal("300.00"))

    await env.feed(env.upd.message(HUMAN, "/currency"))
    assert env.sent[-1] == texts.input_currency_status("GEL", "RUB")
    await env.feed(env.upd.message(HUMAN, "/currency off"))
    assert env.sent[-1] == texts.input_currency_off("RUB")
    await env.feed(env.upd.message(HUMAN, "/currency XYZ"))
    assert env.sent[-1] == "Не знаю валюту XYZ"


async def test_change_base_currency_recalculates(env):
    space = await env.onboard()
    await load_rates(env.sessionmaker, TODAY)
    env.llm.answer("такси 825", intent="expense", amount=825, category="Транспорт")
    env.llm.answer("50 лари", intent="expense", amount=50, currency="GEL")
    await env.feed(env.upd.message(HUMAN, "такси 825"))
    await env.feed(env.upd.message(HUMAN, "50 лари"))

    await env.feed(env.upd.message(HUMAN, "/settings"))
    assert env.sent[-1].startswith("Настройки — личный бюджет\nВалюта: RUB")
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="set", value="USD").pack()))
    assert env.sent[-1] == texts.confirm_recalc("RUB", "USD", 2)
    assert (await env.space(space.id)).base_currency == "RUB"  # без подтверждения не меняем

    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="confirm", value="USD").pack()))
    assert env.sent[-1] == texts.base_currency_changed("USD", 2)
    assert (await env.space(space.id)).base_currency == "USD"
    taxi, gel = await env.txs()
    assert (taxi.exchange_rate, taxi.base_amount) == (Decimal("0.01212121"), Decimal("10.00"))
    assert (gel.exchange_rate, gel.base_amount) == (Decimal("0.40000000"), Decimal("20.00"))


async def test_change_base_currency_without_rate_changes_nothing(env, session):
    space = await env.onboard()
    await load_rates(env.sessionmaker, TODAY)
    env.llm.answer("такси 825", intent="expense", amount=825, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 825"))
    # курс RUB «пропал» из последней загрузки после записи — пересчёт в USD невозможен
    await session.execute(CurrencyRate.__table__.delete().where(CurrencyRate.quote == "RUB"))
    await session.commit()

    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="confirm", value="USD").pack()))
    assert env.sent[-1] == texts.no_rate("RUB")
    assert (await env.space(space.id)).base_currency == "RUB"
    [tx] = await env.txs()
    assert (tx.exchange_rate, tx.base_amount) == (Decimal("1.00000000"), Decimal("825.00"))


async def test_empty_space_changes_currency_immediately_via_text(env):
    space = await env.onboard()
    await load_rates(env.sessionmaker, TODAY, KZT="450")
    await env.feed(env.upd.message(HUMAN, "/settings"))
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="other").pack()))
    assert env.sent[-1] == texts.ASK_CURRENCY_CODE
    await env.feed(env.upd.message(HUMAN, "kzt", reply_to_bot=env.bot.session.last_message_id))
    assert env.sent[-1] == texts.base_currency_changed("KZT", 0)
    assert (await env.space(space.id)).base_currency == "KZT"
    assert env.llm.calls == []  # ввод кода не ушёл в разбор трат


async def test_onboarding_rejects_unknown_custom_currency(env):
    await load_rates(env.sessionmaker, TODAY)
    await env.feed(env.upd.message(HUMAN, "/start"))
    from catcash.bot.callback_data import OnboardingCb

    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="cur_other").pack()))
    await env.feed(env.upd.message(HUMAN, "QQQ"))
    assert env.sent[-1] == "Не знаю валюту QQQ"
    await env.feed(env.upd.message(HUMAN, "gel"))
    assert env.sent[-1].startswith(texts.onboarding_confirm("GEL", "", "")[:40])
    assert "Валюта: GEL" in env.sent[-1]
