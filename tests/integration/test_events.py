"""Продуктовая аналитика: таблица events (specs/v2.md, В16)."""

import pytest
from sqlalchemy import select

from catcash.bot.callback_data import OnboardingCb
from catcash.db.models import Event
from catcash.i18n import ru
from tests.integration.test_handlers_records import GROUP, HUMAN, Env


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def events(session) -> list[tuple[str, dict]]:
    rows = await session.scalars(
        select(Event).order_by(Event.id).execution_options(populate_existing=True)
    )
    return [(e.name, e.props) for e in rows]


async def test_onboarding_funnel(env, session):
    await env.feed(env.upd.message(HUMAN, "/start"))
    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="cur", value="GEL").pack()))
    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="tz", value="Asia/Tbilisi").pack()))
    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="ok").pack()))

    assert await events(session) == [
        ("personal_space_created", {"language": "ru"}),
        ("command", {"command": "start"}),
        ("onboarding_currency", {"currency": "GEL", "custom": False}),
        ("button", {"prefix": "ob", "action": "cur"}),
        ("onboarding_timezone", {"via": "button"}),
        ("button", {"prefix": "ob", "action": "tz"}),
        ("onboarding_done", {}),
        ("button", {"prefix": "ob", "action": "ok"}),
    ]
    rows = list(await session.scalars(select(Event).order_by(Event.id)))
    assert all(e.user_id is not None for e in rows)
    # /start пришёл, когда личного спейса ещё не было
    assert [e.space_id is None for e in rows] == [False, True] + [False] * 6


async def test_first_record_tips_after_onboarding(env, session):
    await env.feed(env.upd.message(HUMAN, "/start"))
    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="ok").pack()))
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    env.llm.answer("кофе 300", intent="expense", amount=300, category="Кафе и рестораны")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    assert env.sent[-1] == ru.FIRST_RECORD_TIPS
    await env.feed(env.upd.message(HUMAN, "кофе 300"))
    assert env.sent.count(ru.FIRST_RECORD_TIPS) == 1


async def test_first_record_once(env, session):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    env.llm.answer("кофе 300", intent="expense", amount=300, category="Кафе и рестораны")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    await env.feed(env.upd.message(HUMAN, "кофе 300"))

    first = [props for name, props in await events(session) if name == "first_record"]
    assert first == [{"type": "EXPENSE"}]


async def test_command_props_have_no_arguments(env, session):
    await env.onboard(HUMAN)
    await env.feed(env.upd.message(HUMAN, "/report сентябрь"))
    await env.feed(env.upd.message(HUMAN, "просто текст без команды"))  # не команда

    assert [e for e in await events(session) if e[0] == "command"] == [
        ("command", {"command": "report"})
    ]


async def test_family_space_created(env, session):
    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    assert ("family_space_created", {"language": "ru"}) in await events(session)


async def test_tips_after_balance_fix_and_in_group(env, session):
    """Сверка баланса — не первая запись; в группе «что ещё умею» тоже приходит (В2, В22)."""
    await env.feed(env.upd.message(HUMAN, "/start"))
    await env.feed(env.upd.callback(HUMAN, OnboardingCb(action="ok").pack()))
    await env.feed(env.upd.message(HUMAN, "/balance 5000"))
    question = env.bot.session.visible()[-1]
    adjust = question.reply_markup.inline_keyboard[1][0].callback_data
    await env.feed(env.upd.callback(HUMAN, adjust, message_id=question.message_id))
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    assert env.sent[-1] == ru.FIRST_RECORD_TIPS

    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    welcome = env.bot.session.visible()[-1]
    ok = OnboardingCb(action="ok").pack()
    await env.feed(env.upd.callback(HUMAN, ok, chat=GROUP, message_id=welcome.message_id))
    assert env.sent[-1] == ru.GROUP_DONE
    await env.feed(env.upd.message(HUMAN, "такси 1200", chat=GROUP))
    assert env.sent[-1] == ru.FIRST_RECORD_TIPS
