"""Бюджет по фактическим тратам (specs/v2.md В12)."""

from datetime import timedelta
from decimal import Decimal

import pytest

from catcash.bot.callback_data import BudgetSuggestCb
from catcash.i18n import ru as texts
from catcash.services import budget_suggest
from tests.integration.test_reports import HUMAN, TODAY, Env


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def seed(env: Env, space_id: int, groceries: int = 10) -> None:
    """Продукты по 1 000 (первая — 20 дней назад) и такси 300: в месяц ≈ 15 200 → 16 000
    и 456 → 500."""
    for i in range(groceries):
        await env.add(space_id, HUMAN, "expense", 1000, TODAY - timedelta(days=20 - i),
                      category="Продукты")  # fmt: skip
    await env.add(space_id, HUMAN, "expense", 300, TODAY - timedelta(days=5), category="Транспорт")


async def budget(env: Env):
    await env.feed(env.upd.message(HUMAN, "/budget"))
    return env.bot.session.visible()[-1]


async def press(env: Env, message, action: str) -> None:
    data = BudgetSuggestCb(action=action).pack()
    await env.feed(env.upd.callback(HUMAN, data, message_id=message.message_id))


def test_round_up():
    assert [budget_suggest.round_up(Decimal(v)) for v in ("456", "10000", "15200.5")] == [
        Decimal(500), Decimal(10000), Decimal(16000),
    ]  # fmt: skip


async def test_suggestion_needs_enough_history(env):
    space = await env.onboard()
    await seed(env, space.id, groceries=8)  # 9 расходов < 10
    message = await budget(env)
    assert texts.BUDGET_SUGGEST_HEAD not in message.text


async def test_budget_shows_suggestion_and_saves_it(env):
    space = await env.onboard()
    await seed(env, space.id)
    message = await budget(env)
    assert texts.BUDGET_SUGGEST_HEAD in message.text
    assert "🛒 Продукты ≈ 16 000" in message.text and "🚕 Транспорт ≈ 500" in message.text
    buttons = [b.text for row in message.reply_markup.inline_keyboard for b in row]
    assert buttons == [
        texts.BTN_SAVE_BUDGET, texts.BTN_EDIT_BUDGET, texts.BTN_NO_THANKS, texts.BTN_RECONCILE,
    ]  # fmt: skip

    await press(env, message, "save")
    assert env.sent[-1].startswith(texts.TEMPLATE_HEAD)
    # шаблон есть — больше не предлагаем
    assert texts.BUDGET_SUGGEST_HEAD not in (await budget(env)).text


async def test_edit_prefills_template(env):
    space = await env.onboard()
    await seed(env, space.id)
    await press(env, await budget(env), "edit")
    assert env.sent[-1] == texts.TEMPLATE_EDIT_PROMPT + "\nПродукты 16000\nТранспорт 500"
    await env.feed(
        env.upd.message(HUMAN, "Продукты 20000", reply_to_bot=env.bot.session.last_message_id)
    )
    assert env.sent[-1].startswith(texts.TEMPLATE_HEAD) and "20 000" in env.sent[-1]


async def test_decline_pauses_suggestion(env):
    space = await env.onboard()
    await seed(env, space.id)
    await press(env, await budget(env), "no")
    assert texts.BUDGET_SUGGEST_HEAD not in (await budget(env)).text
