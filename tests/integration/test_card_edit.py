"""Меню правки карточки (specs/v2.md В7) и память спейса (В8)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from catcash.bot.callback_data import TxCb
from catcash.db.models import BudgetAllocation, Category, CurrencyRate, SpaceHint
from catcash.i18n import ru as texts
from tests.integration.test_handlers_records import HUMAN, Env


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def say(env: Env, text: str, **answer):
    env.llm.answer(text, **answer)
    await env.feed(env.upd.message(HUMAN, text))
    return (await env.txs())[-1]


async def press(env: Env, tx, action: str, **fields) -> None:
    data = TxCb(action=action, id=tx.id, **fields).pack()
    await env.feed(env.upd.callback(HUMAN, data, message_id=tx.bot_message_id))


async def category(env: Env, name: str) -> Category:
    return await env.session.scalar(select(Category).where(Category.name == name))


async def reply_to_prompt(env: Env, text: str) -> None:
    await env.feed(env.upd.message(HUMAN, text, reply_to_bot=env.bot.session.last_message_id))


async def test_change_type_to_income_then_category(env):
    await env.onboard(HUMAN)
    tx = await say(env, "возврат 500", intent="expense", amount=500, note="возврат")
    await press(env, tx, "settype", value="income")
    [tx] = await env.txs()
    assert (tx.type, tx.category_id) == ("INCOME", (await category(env, "Прочие доходы")).id)
    assert env.sent[-1].startswith("💰")
    refunds = await category(env, "Возвраты")
    await press(env, tx, "cat", category_id=refunds.id)
    [tx] = await env.txs()
    assert tx.category_id == refunds.id


async def test_amount_by_force_reply(env):
    await env.onboard(HUMAN)
    tx = await say(env, "такси 1200", intent="expense", amount=1200, category="Транспорт")
    await press(env, tx, "amount")
    assert env.sent[-1] == texts.ASK_NEW_AMOUNT
    await reply_to_prompt(env, "abc")
    assert env.sent[-1] == texts.BAD_AMOUNT
    await reply_to_prompt(env, "100+50")
    [tx] = await env.txs()
    assert (tx.original_amount, tx.base_amount) == (Decimal("150.00"), Decimal("150.00"))
    assert len(env.llm.calls) == 1  # сумма — без LLM


async def test_new_category_by_force_reply(env):
    await env.onboard(HUMAN)
    tx = await say(env, "корм 900", intent="expense", amount=900, note="корм")
    await press(env, tx, "newcat")
    await reply_to_prompt(env, "🐾 Питомцы")
    pets = await category(env, "Питомцы")
    [tx] = await env.txs()
    assert (pets.kind, pets.emoji, tx.category_id) == ("expense", "🐾", pets.id)


async def test_type_debt_asks_name(env):
    await env.onboard(HUMAN)
    tx = await say(env, "Сане 2000", intent="expense", amount=2000)
    await press(env, tx, "settype", value="debt")
    assert env.sent[-1] == texts.DEBT_WHO
    await reply_to_prompt(env, "Саня")
    [tx] = await env.txs()
    assert (tx.type, tx.counterparty, tx.direction, tx.category_id) == ("DEBT", "Саня", "out", None)


async def test_type_to_budget_makes_allocation(env):
    await env.onboard(HUMAN)
    tx = await say(env, "+2000 еда", intent="expense", amount=2000, category="Продукты")
    await press(env, tx, "settype", value="allocate")
    [tx] = await env.txs()
    assert tx.deleted_at is not None
    allocation = await env.session.scalar(select(BudgetAllocation))
    assert (allocation.base_amount, allocation.bot_message_id) == (
        Decimal("2000.00"), tx.bot_message_id,
    )  # fmt: skip


async def test_category_fix_is_remembered(env):
    await env.onboard(HUMAN)
    tx = await say(env, "кофе 300", intent="expense", amount=300, category="Продукты", note="кофе")
    cafe = await category(env, "Кафе и рестораны")
    await press(env, tx, "cat", category_id=cafe.id)
    hint = await env.session.scalar(select(SpaceHint))
    assert (hint.key, hint.type, hint.category_id) == ("кофе", "EXPENSE", cafe.id)

    # модель снова ошиблась — память поправила; подсказка ушла в промпт
    tx = await say(env, "Кофе 250", intent="expense", amount=250, category="Продукты", note="Кофе")
    assert tx.category_id == cafe.id
    assert "«кофе» → expense, Кафе и рестораны" in env.llm.calls[-1]["system"]


async def test_currency_fix_is_remembered_per_space(env):
    await env.onboard(HUMAN)
    for quote, rate in (("RUB", "82.5"), ("BYN", "3.3")):
        env.session.add(CurrencyRate(base="USD", quote=quote, rate=Decimal(rate),
                                     rate_date=date(2026, 1, 1), source="test"))  # fmt: skip
    await env.session.commit()
    tx = await say(env, "50 рублей такси", intent="expense", amount=50, currency="RUB",
                   category="Транспорт", note="такси")  # fmt: skip
    await press(env, tx, "setcur", value="BYN")
    [tx] = await env.txs()
    assert tx.original_currency.strip() == "BYN"
    assert tx.base_amount == Decimal("1250.00")  # 50 BYN × 82.5 / 3.3

    tx = await say(env, "30 рублей кофе", intent="expense", amount=30, currency="RUB",
                   category="Кафе и рестораны", note="кофе")  # fmt: skip
    assert tx.original_currency.strip() == "BYN"
    # код валюты написан явно — алиас не применяется
    tx = await say(env, "30 RUB кофе", intent="expense", amount=30, currency="RUB",
                   category="Кафе и рестораны", note="кофе")  # fmt: skip
    assert tx.original_currency.strip() == "RUB"


async def test_voice_reply_to_card_edits_record(env):
    """Голосовой ответ на карточку — правка, а не новая запись (проверка на дев-боте)."""
    from datetime import timedelta

    from aiogram.types import Voice

    await env.onboard(HUMAN)
    tx = await say(env, "такси 1200", intent="expense", amount=1200, category="Транспорт",
                   note="такси")  # fmt: skip
    env.bot.session.files["fix"] = "трата была вчера".encode()
    yesterday = tx.spent_at.date() - timedelta(days=1)
    env.llm.answer(
        "voice:трата была вчера", intent="expense", amount=1200, category="Транспорт",
        note="такси", date=yesterday.isoformat(), transcript="Трата была вчера",
    )  # fmt: skip
    voice = Voice(file_id="fix", file_unique_id="fix", duration=2)
    await env.feed(env.upd.message(HUMAN, voice=voice, reply_to_bot=tx.bot_message_id))
    [tx] = await env.txs()
    assert env.llm.calls[-1]["purpose"] == "correction"
    assert "transcript" in env.llm.calls[-1]["schema"]["properties"]
    assert tx.deleted_at is None and tx.spent_at.date() < tx.message_sent_at.date()
