"""Накопления и долги (specs/v2.md В5, В6)."""

from decimal import Decimal

import pytest

from catcash.bot.callback_data import TxCb
from catcash.i18n import ru as texts
from catcash.services import budgets
from tests.integration.test_handlers_records import HUMAN, NBSP, Env

CUSHION = "Подушка безопасности"


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def say(env: Env, text: str, **answer) -> str:
    env.llm.answer(text, **answer)
    await env.feed(env.upd.message(HUMAN, text))
    return env.sent[-1]


async def balance(env: Env, space) -> Decimal:
    return await budgets.balance(env.session, space.id)


async def test_saving_out_and_withdrawal_with_interest(env):
    space = await env.onboard(HUMAN)
    await say(env, "+50000", intent="income", amount=50000)
    card = await say(env, "отложил 10000 в подушку", intent="saving", amount=10000,
                     category=CUSHION, direction="out")  # fmt: skip
    assert card.splitlines() == [
        f"🏦 10{NBSP}000 RUB → 🛟 {CUSHION} — Герман",
        f"В фонде: 10{NBSP}000 · Баланс: 40{NBSP}000 RUB",
    ]
    assert await balance(env, space) == Decimal(40000)

    # /budget и /report: фонд виден, накопления — не расход
    await env.feed(env.upd.message(HUMAN, "/budget"))
    lines = env.sent[-1].splitlines()
    assert lines[lines.index(f"🏦 Накопления 10{NBSP}000 RUB") + 1] == f"🛟 {CUSHION} 10{NBSP}000"
    await env.feed(env.upd.message(HUMAN, "/report"))
    assert "Расходы: 0 RUB" in env.sent[-1]

    # забрали 12 000 при 10 000 в фонде: 2 000 — доход «Проценты и кэшбэк»
    card = await say(env, "забрал из подушки 12000", intent="saving", amount=12000,
                     category=CUSHION, direction="in")  # fmt: skip
    assert card.splitlines() == [
        f"🏦 10{NBSP}000 RUB ← 🛟 {CUSHION} — Герман",
        f"+ 2{NBSP}000 RUB сверх фонда — доход 🏦 Проценты и кэшбэк",
        f"В фонде: 0 · Баланс: 52{NBSP}000 RUB",
    ]
    *_, withdrawal, interest = await env.txs()
    assert (withdrawal.type, withdrawal.direction, withdrawal.base_amount) == (
        "SAVING", "in", Decimal("10000.00"),
    )  # fmt: skip
    assert (interest.type, interest.base_amount, interest.bot_message_id) == (
        "INCOME", Decimal("2000.00"), None,
    )  # fmt: skip
    assert await balance(env, space) == Decimal(52000)

    # удаление снятия убирает и «проценты»
    await env.feed(env.upd.callback(HUMAN, TxCb(action="del", id=withdrawal.id).pack()))
    assert await balance(env, space) == Decimal(40000)


async def test_saving_defaults_to_default_fund(env):
    await env.onboard(HUMAN)
    card = await say(env, "отложил 5000", intent="saving", amount=5000)
    assert card.startswith(f"🏦 5{NBSP}000 RUB → 📈 Инвестиции")


async def test_debts_lifecycle(env):
    space = await env.onboard(HUMAN)
    card = await say(env, "одолжил Сане 2000", intent="debt", amount=2000,
                     counterparty="Саня", direction="out")  # fmt: skip
    assert card.splitlines() == [
        f"🤝 Дали в долг 2{NBSP}000 RUB · Саня — Герман",
        f"Саня: должны вам 2{NBSP}000 RUB",
    ]
    assert await balance(env, space) == Decimal(-2000)
    # известные имена уходят в промпт
    reply = await say(env, "Саня вернул 2000", intent="debt", amount=2000,
                      counterparty="саня", direction="in")  # fmt: skip
    assert "Известные должники и кредиторы: Саня." in env.llm.calls[-1]["system"]
    assert reply.splitlines() == [
        f"🤝 Вам вернули 2{NBSP}000 RUB · саня — Герман",
        "саня: в расчёте ✅",
    ]
    await env.feed(env.upd.message(HUMAN, "/debts"))
    assert env.sent[-1] == texts.NO_DEBTS

    card = await say(env, "занял у мамы 10000", intent="debt", amount=10000,
                     counterparty="мама", direction="in")  # fmt: skip
    assert card.splitlines()[0] == f"🤝 Взяли в долг 10{NBSP}000 RUB · мама — Герман"
    assert await balance(env, space) == Decimal(10000)
    reply = await say(env, "кто кому должен?", intent="question",
                      query={"metric": "debts"})  # fmt: skip
    assert reply == f"🤝 Вы должны\nмама — 10{NBSP}000 RUB"
    card = await say(env, "вернул маме 4000", intent="debt", amount=4000,
                     counterparty="мама", direction="out")  # fmt: skip
    assert card.splitlines() == [
        f"🤝 Вернули долг 4{NBSP}000 RUB · мама — Герман",
        f"мама: вы должны 6{NBSP}000 RUB",
    ]
    # долги — не расходы и не доходы
    await env.feed(env.upd.message(HUMAN, "/report"))
    assert "Расходы: 0 RUB" in env.sent[-1] and "Доходы: 0 RUB" in env.sent[-1]


async def test_debt_without_name_asks_who(env):
    await env.onboard(HUMAN)
    reply = await say(env, "дал в долг 500", intent="debt", amount=500, direction="out")
    assert reply == texts.DEBT_WHO
    assert await env.txs() == []


async def test_transfer_between_funds(env):
    """«перенеси 3000 из подушки в накопления» — две записи, баланс не меняется (specs/v2 В21)."""
    space = await env.onboard(HUMAN)
    await say(env, "+50000", intent="income", amount=50000)
    await say(env, "отложил 10000 в подушку", intent="saving", amount=10000,
              category=CUSHION, direction="out")  # fmt: skip
    text = "перенеси 3000 из подушки в накопления"
    card = await say(env, text, intent="saving", amount=3000, category="Накопления",
                     from_category=CUSHION, direction="out")  # fmt: skip
    assert card.splitlines() == [
        f"🔁 3{NBSP}000 RUB: 🛟 {CUSHION} → 🐷 Накопления — Герман",
        f"🛟 {CUSHION} 7{NBSP}000 · 🐷 Накопления 3{NBSP}000",
    ]
    assert await balance(env, space) == Decimal(40000)
    *_, target, source = await env.txs()
    assert (target.direction, source.direction, source.bot_message_id) == ("out", "in", None)

    # правка суммы меняет обе половины, удаление — тоже обе
    await env.feed(env.upd.callback(HUMAN, TxCb(action="amount", id=target.id).pack(),
                                    message_id=target.bot_message_id))  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "2000", reply_to_bot=env.bot.session.last_message_id))
    *_, target, source = await env.txs()
    assert (target.base_amount, source.base_amount) == (Decimal("2000.00"), Decimal("2000.00"))
    await env.feed(env.upd.callback(HUMAN, TxCb(action="del", id=target.id).pack(),
                                    message_id=target.bot_message_id))  # fmt: skip
    *_, target, source = await env.txs()
    assert target.deleted_at is not None and source.deleted_at is not None
    await env.feed(env.upd.message(HUMAN, "/budget"))
    lines = env.sent[-1].splitlines()
    assert lines[lines.index(f"🏦 Накопления 10{NBSP}000 RUB") + 1] == f"🛟 {CUSHION} 10{NBSP}000"


async def test_transfer_more_than_in_fund_is_refused(env):
    await env.onboard(HUMAN)
    await say(env, "отложил 1000 в подушку", intent="saving", amount=1000,
              category=CUSHION, direction="out")  # fmt: skip
    reply = await say(env, "перенеси 5000 из подушки в инвестиции", intent="saving",
                      amount=5000, category="Инвестиции", from_category=CUSHION)  # fmt: skip
    assert reply == texts.fund_short(f"🛟 {CUSHION}", f"1{NBSP}000 RUB")
    assert len(await env.txs()) == 1
