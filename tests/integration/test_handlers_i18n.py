"""Два языка и нижнее меню (SPEC 16): автоопределение, смена языка, перевод категорий."""

from datetime import UTC, datetime

import pytest
from aiogram.methods import EditMessageText, SendMessage, SetMyCommands
from aiogram.types import Chat, ReplyKeyboardMarkup, ReplyKeyboardRemove, User
from sqlalchemy import select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import LangCb, OnboardingCb
from catcash.config import Settings
from catcash.db.models import Category, InboundMessage, Space, Transaction
from catcash.db.models import User as DbUser
from catcash.i18n import en, ru
from catcash.services import context, spaces
from catcash.services.spaces import SpaceDefaults
from tests.fakes import FakeLLM, UpdateFactory, make_bot

RU_USER = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
EN_USER = User(id=333, is_bot=False, first_name="Alex", language_code="de")
GROUP = Chat(id=-500, type="group", title="Семья")
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")


class Env:
    def __init__(self, sessionmaker, session):
        self.llm = FakeLLM()
        self.sessionmaker = sessionmaker
        self.session = session
        settings = Settings(bot_token="42:TEST", database_url="x")
        self.dp = build_dispatcher(sessionmaker, settings, self.llm)
        self.bot = make_bot()
        self.upd = UpdateFactory()

    @property
    def sends(self) -> list[SendMessage]:
        return self.bot.session.of(SendMessage)

    def clear(self) -> None:
        self.bot.session.requests.clear()

    async def feed(self, update) -> None:
        await self.dp.feed_update(self.bot, update)

    async def onboard(self, tg: User) -> Space:
        """Пользователь, начавший до нижнего меню: личный спейс есть, меню не видел."""
        async with self.sessionmaker() as s:
            user = await context.upsert_user(
                s,
                context.TelegramUser(tg.id, tg.first_name, None, tg.language_code),
                DEFAULTS,
            )
            space, _ = await spaces.ensure_personal_space(s, user, DEFAULTS, datetime.now(UTC))
            await s.commit()
            return space

    async def user(self, tg: User) -> DbUser:
        return await self.session.scalar(
            select(DbUser)
            .where(DbUser.telegram_user_id == tg.id)
            .execution_options(populate_existing=True)
        )

    async def space(self, space_id: int) -> Space:
        return await self.session.get(Space, space_id, populate_existing=True)

    async def categories(self, space_id: int) -> dict[str | None, str]:
        rows = await self.session.scalars(
            select(Category)
            .where(Category.space_id == space_id)
            .execution_options(populate_existing=True)
        )
        return {c.default_key or c.name: c.name for c in rows}

    async def inbound_count(self) -> int:
        return len(list(await self.session.scalars(select(InboundMessage))))


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def test_language_detected_on_start(env):
    await env.feed(env.upd.message(EN_USER, "/start"))

    [ask] = env.sends
    assert ask.text == en.ASK_CURRENCY
    assert ask.reply_markup.inline_keyboard[-1][0].text == en.SWITCH_LANGUAGE
    user = await env.user(EN_USER)
    assert user.language == "en"
    names = await env.categories(user.personal_space_id)
    assert names["groceries"] == "Groceries" and names["other_income"] == "Other income"
    assert (await env.space(user.personal_space_id)).name == "Personal"


async def test_switch_language_during_onboarding(env):
    await env.feed(env.upd.message(RU_USER, "/start"))
    await env.feed(env.upd.callback(RU_USER, LangCb(code="en", onboarding=True).pack()))

    [edit] = env.bot.session.of(EditMessageText)
    assert edit.text == en.ASK_CURRENCY
    user = await env.user(RU_USER)
    assert user.language == "en"
    space = await env.space(user.personal_space_id)
    assert (space.language, space.name) == ("en", "Personal")
    assert (await env.categories(space.id))["transport"] == "Transport"

    # онбординг продолжается уже по-английски и заканчивается нижним меню
    await env.feed(env.upd.callback(RU_USER, OnboardingCb(action="cur", value="EUR").pack()))
    await env.feed(
        env.upd.callback(RU_USER, OnboardingCb(action="tz", value="Europe/Berlin").pack())
    )
    done = env.sends[-1]
    assert done.text == en.ONBOARDING_DONE
    assert isinstance(done.reply_markup, ReplyKeyboardMarkup)
    assert done.reply_markup.keyboard[0][0].text == en.MENU_BUDGET
    assert (await env.user(RU_USER)).menu_language == "en"


async def test_menu_appears_once_for_existing_users(env):
    await env.onboard(RU_USER)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")

    await env.feed(env.upd.message(RU_USER, "такси 1200"))
    card, hint = env.sends
    assert card.text.startswith("✅") and hint.text == ru.MENU_HINT
    assert isinstance(hint.reply_markup, ReplyKeyboardMarkup)
    assert hint.reply_markup.is_persistent and hint.reply_markup.resize_keyboard

    env.clear()
    await env.feed(env.upd.message(RU_USER, "такси 1200", message_id=999))
    assert [m.text for m in env.sends if m.text == ru.MENU_HINT] == []


async def test_menu_button_switches_language_and_translates_categories(env):
    space = await env.onboard(RU_USER)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    await env.feed(env.upd.message(RU_USER, "такси 1200"))
    async with env.sessionmaker() as s:
        # своя категория, переименованная стартовая и своя «Gifts», которая займёт перевод
        await spaces.add_category(s, await s.get(Space, space.id), "🐱 Кот")
        home = await s.scalar(select(Category).where(Category.default_key == "home"))
        await spaces.rename_category(s, await s.get(Space, space.id), home.id, "🏡 Квартира")
        await spaces.add_category(s, await s.get(Space, space.id), "🎀 Gifts")
        await s.commit()
    [tx] = list(await env.session.scalars(select(Transaction)))
    env.clear()

    await env.feed(env.upd.message(RU_USER, ru.MENU_LANGUAGE))  # «🌐 English» — сразу

    [confirm] = env.sends
    assert confirm.text == f"{en.LANGUAGE_SET}\n{en.LANGUAGE_CATEGORIES_RENAMED}"
    assert confirm.reply_markup.keyboard[0][0].text == en.MENU_BUDGET
    assert env.bot.session.of(SetMyCommands)[-1].commands[0].description == "This month's budget"
    names = await env.categories(space.id)
    assert names["transport"] == "Transport" and names["other"] == "Other"
    assert names["Кот"] == "Кот" and names["Квартира"] == "Квартира"
    assert names["gifts"] == "Подарки"  # «Gifts» занято своей категорией — не трогаем
    await env.session.refresh(tx)
    assert (await env.session.get(Category, tx.category_id)).name == "Transport"
    assert (await env.user(RU_USER)).language == "en"
    assert (await env.inbound_count()) == 1  # кнопка меню не ушла в LLM

    await env.feed(env.upd.message(RU_USER, en.MENU_LANGUAGE))  # и обратно
    assert (await env.categories(space.id))["transport"] == "Транспорт"


async def test_menu_buttons_on_both_languages(env):
    await env.onboard(RU_USER)
    await env.feed(env.upd.message(RU_USER, ru.MENU_BUDGET))
    await env.feed(env.upd.message(RU_USER, en.MENU_REPORT))  # клавиатура осталась на другом языке
    budget, *_rest = env.sends
    assert budget.text.startswith("Бюджет") and "📊 Отчёт" in env.sends[-1].text
    assert await env.inbound_count() == 0


async def test_group_language_and_no_bottom_keyboard(env):
    await env.feed(env.upd.my_chat_member(RU_USER, GROUP, "left", "member"))
    [welcome] = env.sends
    assert welcome.text == ru.GROUP_WELCOME
    assert isinstance(welcome.reply_markup, ReplyKeyboardRemove)

    await env.feed(env.upd.message(RU_USER, "/lang", chat=GROUP))
    assert env.sends[-1].text == ru.CHOOSE_LANGUAGE
    await env.feed(env.upd.callback(RU_USER, LangCb(code="en").pack(), chat=GROUP))

    assert env.sends[-1].text.startswith(en.LANGUAGE_SET)
    assert env.sends[-1].reply_markup is None  # в группе нижней клавиатуры нет
    group = await env.session.scalar(
        select(Space)
        .where(Space.telegram_chat_id == GROUP.id)
        .execution_options(populate_existing=True)
    )
    assert group.language == "en"
    assert (await env.user(RU_USER)).language == "ru"  # язык в личке не меняется

    env.llm.answer("taxi 12", intent="expense", amount=12, category="Transport", note="taxi")
    await env.feed(env.upd.message(RU_USER, "taxi 12", chat=GROUP))
    assert env.sends[-1].text == "✅ 12 USD · 🚕 Transport · «taxi» · today — Герман"
