"""Хендлеры этапа 1 через Dispatcher с фейковым Bot (SPEC 8.1, 8.2)."""

import pytest
from aiogram.types import Chat, Location, User
from sqlalchemy import func, select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import LangCb, OnboardingCb
from catcash.config import Settings
from catcash.db.models import PendingInput, Space
from catcash.db.models import User as DbUser
from catcash.i18n import en
from catcash.i18n import ru as texts
from catcash.services import timeutil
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


def confirm(currency: str, tz: str) -> str:
    return texts.onboarding_confirm(currency, tz, timeutil.utc_offset_label(tz))


def group_confirm(currency: str = "USD", tz: str = "Europe/Moscow") -> str:
    return texts.group_confirm(currency, tz, timeutil.utc_offset_label(tz))


async def test_start_onboarding_one_tap(env, session):
    """Угаданные валюта и пояс подтверждаются одним нажатием (specs/v2.md, В2)."""
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    assert bot.session.sent_texts()[-1] == confirm("RUB", "Europe/Moscow")
    space = await personal_space(session, HUMAN.id)
    assert space is not None and space.timezone == "Europe/Moscow"

    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="ok").pack()))
    assert bot.session.sent_texts()[-1] == texts.ONBOARDING_DONE

    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    assert bot.session.sent_texts()[-1] == texts.START_AGAIN
    assert await count_spaces(session) == 1


async def test_change_currency_and_timezone_before_confirm(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="cur_menu").pack()))
    assert bot.session.sent_texts()[-1] == texts.ASK_CURRENCY
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="cur", value="GEL").pack()))
    assert bot.session.sent_texts()[-1] == confirm("GEL", "Europe/Moscow")

    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="tz_list").pack()))
    assert texts.CHOOSE_TIMEZONE in bot.session.sent_texts()
    await dp.feed_update(
        bot, upd.callback(HUMAN, OnboardingCb(action="tz", value="Asia/Tbilisi").pack())
    )
    assert bot.session.sent_texts()[-1] == confirm("GEL", "Asia/Tbilisi")
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="ok").pack()))
    assert bot.session.sent_texts()[-1] == texts.ONBOARDING_DONE

    space = await personal_space(session, HUMAN.id)
    assert (space.base_currency, space.timezone) == ("GEL", "Asia/Tbilisi")


async def test_currency_guessed_from_language(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(OTHER, "/start"))  # language_code = ka
    assert bot.session.sent_texts()[-1] == confirm("GEL", "Asia/Tbilisi")


async def test_custom_currency_via_pending_input(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="cur_other").pack()))
    assert bot.session.sent_texts()[-1] == texts.ASK_CURRENCY_CODE

    await dp.feed_update(bot, upd.message(HUMAN, "тенге"))
    assert bot.session.sent_texts()[-1] == texts.BAD_CURRENCY_CODE

    await dp.feed_update(bot, upd.message(HUMAN, "kzt"))
    assert bot.session.sent_texts()[-1] == confirm("KZT", "Europe/Moscow")
    assert (await personal_space(session, HUMAN.id)).base_currency == "KZT"
    assert await session.scalar(select(func.count()).select_from(PendingInput)) == 0


async def test_timezone_from_location(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "/start"))
    await dp.feed_update(bot, upd.callback(HUMAN, OnboardingCb(action="tz_list").pack()))
    await dp.feed_update(
        bot, upd.message(HUMAN, location=Location(latitude=40.18, longitude=44.51))
    )
    assert bot.session.sent_texts()[-1] == confirm("RUB", "Asia/Yerevan")
    assert (await personal_space(session, HUMAN.id)).timezone == "Asia/Yerevan"


async def test_any_private_message_without_space_starts_onboarding(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(HUMAN, "такси 1200"))
    assert bot.session.sent_texts() == [confirm("RUB", "Europe/Moscow")]
    assert await personal_space(session, HUMAN.id) is not None


async def test_bot_added_removed_readded_to_group(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    assert bot.session.sent_texts() == [group_confirm()]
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
    assert bot.session.sent_texts()[-1] == group_confirm()
    assert await count_spaces(session) == 1


async def test_group_message_before_add_event_creates_space(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.message(OTHER, "/help", chat=GROUP))
    assert bot.session.sent_texts() == [group_confirm(), texts.HELP]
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


async def test_group_onboarding_with_buttons(env, session):
    """Группа (specs/v2 В22): «Всё верно?» с кнопками — пояс списком, язык группы, своя валюта
    ответом на вопрос; потом просьба о первой трате."""
    dp, bot, upd = env
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    welcome = bot.session.visible()[-1]
    assert welcome.text == group_confirm()
    assert len(welcome.reply_markup.inline_keyboard) == 3  # ok · валюта+пояс · язык

    # пояс — только список: геопозицию в группе не спросить, в личку ничего не уходит
    await dp.feed_update(
        bot,
        upd.callback(
            OTHER, OnboardingCb(action="tz_list").pack(), chat=GROUP, message_id=welcome.message_id
        ),
    )
    assert all(m.chat_id == GROUP.id for m in bot.session.visible())
    await dp.feed_update(
        bot,
        upd.callback(
            OTHER,
            OnboardingCb(action="tz", value="Asia/Tbilisi").pack(),
            chat=GROUP,
            message_id=welcome.message_id,
        ),
    )
    family = await session.scalar(
        select(Space)
        .where(Space.telegram_chat_id == GROUP.id)
        .execution_options(populate_existing=True)
    )
    assert family.timezone == "Asia/Tbilisi"
    assert (await personal_space(session, OTHER.id)) is None  # личный спейс не трогаем

    # своя валюта — ответом на вопрос; обычное сообщение в группе ввод не перехватывает
    await dp.feed_update(
        bot,
        upd.callback(
            OTHER,
            OnboardingCb(action="cur_other").pack(),
            chat=GROUP,
            message_id=welcome.message_id,
        ),
    )
    assert bot.session.sent_texts()[-1] == texts.ASK_CURRENCY_CODE
    prompt_id = bot.session.last_message_id
    await dp.feed_update(bot, upd.message(OTHER, "GEL", chat=GROUP, reply_to_bot=prompt_id))
    assert bot.session.sent_texts()[-1] == group_confirm("GEL", "Asia/Tbilisi")

    await dp.feed_update(
        bot,
        upd.callback(
            OTHER, OnboardingCb(action="ok").pack(), chat=GROUP, message_id=welcome.message_id
        ),
    )
    assert bot.session.sent_texts()[-1] == texts.GROUP_DONE


async def test_group_onboarding_language_button(env, session):
    dp, bot, upd = env
    await dp.feed_update(bot, upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    welcome = bot.session.visible()[-1]
    data = LangCb(code="en", onboarding=True).pack()
    await dp.feed_update(bot, upd.callback(OTHER, data, chat=GROUP, message_id=welcome.message_id))
    family = await session.scalar(
        select(Space)
        .where(Space.telegram_chat_id == GROUP.id)
        .execution_options(populate_existing=True)
    )
    assert family.language == "en"
    assert bot.session.visible()[-1].text == en.group_confirm(
        "USD", "Europe/Moscow", timeutil.utc_offset_label("Europe/Moscow")
    )
