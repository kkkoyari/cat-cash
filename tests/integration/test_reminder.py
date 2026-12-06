"""Вечернее напоминание (specs/v2.md В13)."""

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest
from aiogram.methods import SendMessage

from catcash.bot.callback_data import SettingsCb
from catcash.db.models import Space
from catcash.i18n import ru as texts
from catcash.scheduler import jobs
from tests.integration.test_reports import HUMAN, Env

TZ = ZoneInfo("Europe/Moscow")


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


def reminders(env: Env) -> list[SendMessage]:
    return [m for m in env.bot.session.of(SendMessage) if m.text == texts.REMINDER_TEXT]


async def test_settings_set_and_turn_off(env):
    space = await env.onboard()
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="remind").pack()))
    assert env.sent[-1] == texts.CHOOSE_REMINDER
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="remind_set", value="21").pack()))
    assert env.sent[-1].startswith(texts.reminder_set("21:00"))
    assert "Напоминание: 21:00" in env.sent[-1]
    fresh = await env.session.get(Space, space.id, populate_existing=True)
    assert fresh.reminder_time == time(21)
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="remind_set", value="off").pack()))
    fresh = await env.session.get(Space, space.id, populate_existing=True)
    assert fresh.reminder_time is None


async def test_reminder_once_when_nothing_recorded(env):
    await env.onboard()
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="remind_set", value="21").pack()))
    today = datetime.now(TZ).date()

    def at(hour: int, minute: int = 0) -> datetime:
        return datetime(today.year, today.month, today.day, hour, minute, tzinfo=TZ).astimezone(UTC)

    await jobs.daily_reminder(env.bot, env.sessionmaker, now=at(20, 45))  # ещё рано
    assert reminders(env) == []
    await jobs.daily_reminder(env.bot, env.sessionmaker, now=at(21, 0))
    await jobs.daily_reminder(env.bot, env.sessionmaker, now=at(21, 15))  # второй раз — нет
    [sent] = reminders(env)
    assert sent.chat_id == HUMAN.id


async def test_no_reminder_when_something_recorded(env):
    space = await env.onboard()
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="remind_set", value="20").pack()))
    today = datetime.now(TZ).date()
    await env.add(space.id, HUMAN, "expense", 100, today, category="Продукты")
    late = datetime(today.year, today.month, today.day, 23, 59, tzinfo=TZ).astimezone(UTC)
    await jobs.daily_reminder(env.bot, env.sessionmaker, now=late)
    assert reminders(env) == []
