"""Вопросы о балансе, бюджете и накоплениях (specs/v2.md В20)."""

import pytest

from catcash.i18n import ru as texts
from tests.integration.test_handlers_records import HUMAN, NBSP, Env


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def ask(env: Env, text: str, metric: str) -> str:
    env.llm.answer(text, intent="question", query={"metric": metric})
    await env.feed(env.upd.message(HUMAN, text))
    return env.sent[-1]


async def say(env: Env, text: str, **answer) -> None:
    env.llm.answer(text, **answer)
    await env.feed(env.upd.message(HUMAN, text))


async def test_balance_question(env):
    await env.onboard(HUMAN)
    await say(env, "+50000", intent="income", amount=50000)
    await say(env, "такси 1200", intent="expense", amount=1200, category="Транспорт")
    assert await ask(env, "какой у меня баланс?", "balance") == f"💰 Баланс: 48{NBSP}800 RUB"


async def test_budget_question_is_budget_text(env):
    await env.onboard(HUMAN)
    answer = await ask(env, "какой у меня бюджет?", "budget")
    await env.feed(env.upd.message(HUMAN, "/budget"))
    assert env.sent[-1].startswith(answer)


async def test_savings_question(env):
    await env.onboard(HUMAN)
    assert await ask(env, "покажи накопления", "savings") == texts.NO_SAVINGS
    await say(env, "отложил 10000 в подушку", intent="saving", amount=10000,
              category="Подушка безопасности", direction="out")  # fmt: skip
    await say(env, "5000 в инвестиции", intent="saving", amount=5000,
              category="Инвестиции", direction="out")  # fmt: skip
    assert (await ask(env, "покажи накопления", "savings")).splitlines() == [
        f"🏦 Накопления: 15{NBSP}000 RUB",
        f"🛟 Подушка безопасности — 10{NBSP}000",
        f"📈 Инвестиции — 5{NBSP}000",
    ]
