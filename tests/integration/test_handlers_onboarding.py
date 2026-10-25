"""Хендлеры этапа 1 через Dispatcher с фейковым Bot (SPEC 8.1, 8.2)."""

import pytest
from aiogram.types import Chat, Location, User
from sqlalchemy import func, select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import OnboardingCb
from catcash.config import Settings
from catcash.db.models import PendingInput, Space
from catcash.db.models import User as DbUser
from catcash.i18n import ru as texts
from tests.fakes import FakeLLM, UpdateFactory, make_bot

HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
OTHER = User(id=222, is_bot=False, first_name="Вика", language_code="ka")
GROUP = Chat(id=-500, type="group", title="Семья")


@pytest.fixture
def env(sessionmaker):
    settings = Settings(bot_token="42:TEST", database_url="unused")
    return build_dispatcher(sessionmaker, settings, FakeLLM()), make_bot(), UpdateFactory()


async def personal_space(session, tg_id: int) -> Space | None:
    user = await session.scalar(select(DbUser).where(DbUser.telegram_user_id == tg_id))
    if user is None or user.personal_space_id is None:
        return None
    return await session.get(Space, user.personal_space_id, populate_existing=True)


async def count_spaces(session) -> int:
    return await session.scalar(select(func.count()).select_from(Space))


async def test_start_onboarding_happy_path(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    assert bot.session.sent_texts()[-1] == texts.ASK_CURRENCY
    space = await personal_space(session, HUMAN.id)
    assert space is not None and space.timezone == "Europe/Moscow"

    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="cur", value="GEL").pack()))
    sent = bot.session.sent_texts()
    assert texts.currency_chosen("GEL") in sent
    assert sent[-2].startswith("Ваш часовой пояс — Europe/Moscow")

    await dp.feed_update(
        bot, upd.callback(HUMAN, OnboardingCb(action="tz", value="Asia/Tbilisi").pack())
    )
    assert bot.session.sent_texts()[-1] == texts.ONBOARDING_DONE

    space = await personal_space(session, HUMAN.id)
    assert (space.base_currency, space.timezone) == ("GEL", "Asia/Tbilisi")

    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    assert bot.session.sent_texts()[-1] == texts.START_AGAIN
    assert await count_spaces(session) == 1


async def test_custom_currency_via_pending_input(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="cur_other").pack()))
    assert bot.session.sent_texts()[-1] == texts.ASK_CURRENCY_CODE

    await dp.feed_update(bot, upd.message(HUMAN, "тенге"))
    assert bot.session.sent_texts()[-1] == texts.BAD_CURRENCY_CODE

    await dp.feed_update(bot, upd.message(HUMAN, "kzt"))
    assert texts.currency_chosen("KZT") in bot.session.sent_texts()
    assert (await personal_space(session, HUMAN.id)).base_currency == "KZT"
    assert await session.scalar(select(func.count()).select_from(PendingInput)) == 0


async def test_timezone_from_list_and_location(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="tz_list").pack()))
    assert bot.session.sent_texts()[-1] == texts.CHOOSE_TIMEZONE

    await dp.feed_update(
        bot, upd.message(HUMAN, location=Location(latitude=40.18, longitude=44.51))
    )
    assert bot.session.sent_texts()[-1] == texts.ONBOARDING_DONE
    assert (await personal_space(session, HUMAN.id)).timezone == "Asia/Yerevan"


async def test_any_private_message_without_space_starts_onboarding(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "такси 1200"))
    assert bot.session.sent_texts() == [texts.ASK_CURRENCY]
    assert await personal_space(session, HUMAN.id) is not None


async def test_bot_added_removed_readded_to_group(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    assert bot.session.sent_texts() == [texts.GROUP_WELCOME]
    family = await session.scalar(select(Space).where(Space.telegram_chat_id == GROUP.id))
    assert (family.type, family.name, family.status) == ("family", "Семья", "active")

    # повторный апдейт о том же статусе — без дублей и приветствий
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "member", "administrator"))
    assert len(bot.session.sent_texts()) == 1

    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "member", "kicked"))
    await session.refresh(family)
    assert family.status == "archived"

    # сообщения в архивном спейсе игнорируются
    await dp.feed_update(bot, upd.message(OTHER, "такси 1200", chat=GROUP))
    assert len(bot.session.sent_texts()) == 1

    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    await session.refresh(family)
    assert family.status == "active"
    assert bot.session.sent_texts()[-1] == texts.GROUP_WELCOME
    assert await count_spaces(session) == 1


async def test_group_message_before_add_event_creates_space(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(OTHER, "/help", chat=GROUP))
    assert bot.session.sent_texts() == [texts.GROUP_WELCOME, texts.HELP]
    family = await session.scalar(select(Space).where(Space.telegram_chat_id == GROUP.id))
    assert family is not None


async def test_service_messages_and_bots_are_ignored(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(OTHER, chat=GROUP, new_chat_members=[OTHER]))
    robot = User(id=999, is_bot=True, first_name="Robot")
    await dp.feed_update(bot, upd.message(robot, "такси 1200", chat=GROUP))
    assert bot.session.sent_texts() == []
    assert await count_spaces(session) == 0


async def test_group_migrates_to_supergroup(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    await dp.feed_update(bot, upd.message(HUMAN, chat=GROUP, migrate_to_chat_id=-100500))
    super_chat = Chat(id=-100500, type="supergroup", title="Семья")
    await dp.feed_update(bot, upd.message(HUMAN, chat=super_chat, migrate_from_chat_id=GROUP.id))

    spaces_ = (await session.scalars(select(Space))).all()
    assert [s.telegram_chat_id for s in spaces_] == [-100500]
