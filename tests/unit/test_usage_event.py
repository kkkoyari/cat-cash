"""Команды и кнопки → события аналитики без пользовательских значений (specs/v2.md, В16)."""

import pytest
from aiogram.types import User

from catcash.bot.callback_data import FamilyCb, LangCb, OnboardingCb, TxCb
from catcash.bot.middlewares import usage_event
from tests.fakes import UpdateFactory

HUMAN = User(id=111, is_bot=False, first_name="Герман")
upd = UpdateFactory()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/start", ("command", {"command": "start"})),
        ("/Report@catcash_bot сентябрь", ("command", {"command": "report"})),
        ("/currency GEL", ("command", {"command": "currency"})),
        ("такси 1200", None),
        ("/123", None),
    ],
)
def test_message(text, expected):
    assert usage_event(upd.message(HUMAN, text).message) == expected


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (TxCb(action="del", id=42).pack(), {"prefix": "tx", "action": "del"}),
        (OnboardingCb(action="tz", value="Asia/Tbilisi").pack(), {"prefix": "ob", "action": "tz"}),
        (FamilyCb(space_id=7).pack(), {"prefix": "fam"}),  # id не пишем
        (LangCb(code="en").pack(), {"prefix": "lg", "action": "en"}),
    ],
)
def test_callback(data, expected):
    assert usage_event(upd.callback(HUMAN, data).callback_query) == ("button", expected)
