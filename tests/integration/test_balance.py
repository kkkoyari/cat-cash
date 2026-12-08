"""Сверка баланса (specs/v2.md В19): «баланс N», /balance, кнопки-ответы."""

from datetime import date
from decimal import Decimal

import pytest

from catcash.bot.callback_data import TxCb
from catcash.db.models import CurrencyRate
from catcash.i18n import ru as texts
from catcash.services import budgets
from tests.integration.test_handlers_records import HUMAN, NBSP, Env


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


AS_INCOME = f"💰 Записать доход 6{NBSP}000 RUB"


async def income(env: Env, amount: int) -> None:
    text = f"+{amount}"
    env.llm.answer(text, intent="income", amount=amount)
    await env.feed(env.upd.message(HUMAN, text))


async def balance(env: Env, space) -> Decimal:
    return await budgets.balance(env.session, space.id)


def buttons(view) -> dict[str, str]:
    return {b.text: b.callback_data for row in view.reply_markup.inline_keyboard for b in row}


async def press(env: Env, view, text: str) -> None:
    data = buttons(view)[text]
    await env.feed(env.upd.callback(HUMAN, data, message_id=view.message_id))


async def ask(env: Env, text: str, amount: int):
    env.llm.answer(text, intent="set_balance", amount=amount)
    await env.feed(env.upd.message(HUMAN, text))
    return env.bot.session.visible()[-1]


async def test_adjust_only_changes_balance(env):
    space = await env.onboard(HUMAN)
    await income(env, 146000)
    question = await ask(env, "баланс 152000", 152000)
    assert question.text == texts.reconcile_question(
        f"146{NBSP}000 RUB", f"152{NBSP}000 RUB", f"6{NBSP}000 RUB", more=True
    )
    assert question.text.startswith(
        f"В боте 146{NBSP}000 RUB, у вас 152{NBSP}000 RUB — на 6{NBSP}000 RUB больше."
    )
    assert list(buttons(question)) == [
        f"💰 Записать доход 6{NBSP}000 RUB", texts.BTN_ADJUST_ONLY, texts.BTN_CANCEL,
    ]  # fmt: skip
    assert len(await env.txs()) == 1  # до нажатия ничего не сохраняется

    await press(env, question, texts.BTN_ADJUST_ONLY)
    _, fix = await env.txs()
    assert (fix.type, fix.direction, fix.base_amount, fix.category_id) == (
        "ADJUSTMENT", "in", Decimal("6000.00"), None,
    )  # fmt: skip
    assert fix.bot_message_id == question.message_id
    assert await balance(env, space) == Decimal(152000)
    card = env.bot.session.visible()[-1]
    assert card.text.splitlines() == [
        f"⚖ Баланс поправлен: +6{NBSP}000 RUB — Герман",
        f"Баланс: 152{NBSP}000 RUB",
    ]
    assert list(buttons(card)) == [texts.BTN_DELETE]

    # доходы месяца не изменились
    env.llm.answer("сколько я заработал?", intent="question",
                   query={"metric": "sum", "type": "INCOME"})  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "сколько я заработал?"))
    assert f"146{NBSP}000" in env.sent[-1]

    # поправку нельзя править reply-ем, только удалить
    await env.feed(env.upd.message(HUMAN, "не 6000, а 7000", reply_to_bot=fix.bot_message_id))
    assert env.sent[-1] == texts.ADJUSTMENT_NO_EDIT
    await env.feed(env.upd.callback(HUMAN, TxCb(action="del", id=fix.id).pack()))
    assert await balance(env, space) == Decimal(146000)


async def test_difference_as_income(env):
    space = await env.onboard(HUMAN)
    await income(env, 146000)
    question = await ask(env, "у меня 152 000", 152000)
    await press(env, question, AS_INCOME)
    _, tx = await env.txs()
    assert (tx.type, tx.base_amount, tx.note) == ("INCOME", Decimal("6000.00"), texts.BALANCE_NOTE)
    assert await balance(env, space) == Decimal(152000)
    assert env.bot.session.visible()[-1].text.startswith(f"💰 Доход 6{NBSP}000 RUB")
    # двойное нажатие: вопрос уже стал карточкой — ничего не записывается и не меняется
    card = env.bot.session.visible()[-1].text
    await press(env, question, AS_INCOME)
    assert len(await env.txs()) == 2
    assert env.bot.session.visible()[-1].text == card


async def test_negative_difference_as_expense_via_command(env):
    space = await env.onboard(HUMAN)
    await income(env, 146000)
    await env.feed(env.upd.message(HUMAN, "/balance 140000"))
    question = env.bot.session.visible()[-1]
    assert f"на 6{NBSP}000 RUB меньше" in question.text
    await press(env, question, f"💸 Записать расход 6{NBSP}000 RUB")
    _, tx = await env.txs()
    assert (tx.type, tx.base_amount) == ("EXPENSE", Decimal("6000.00"))
    assert await balance(env, space) == Decimal(140000)


async def test_stale_button_shows_new_difference(env):
    space = await env.onboard(HUMAN)
    await income(env, 146000)
    question = await ask(env, "баланс 152000", 152000)
    await income(env, 6000)  # пока думали, записали доход — разницы больше нет
    await press(env, question, AS_INCOME)
    assert len(await env.txs()) == 2
    view = {v.message_id: v for v in env.bot.session.visible()}
    assert view[question.message_id].text == texts.BALANCE_MATCHES
    assert await balance(env, space) == Decimal(152000)


async def test_balance_prompt_and_cancel(env):
    space = await env.onboard(HUMAN)
    await env.feed(env.upd.message(HUMAN, "/balance"))
    assert env.sent[-1] == texts.BALANCE_PROMPT
    prompt_id = env.bot.session.last_message_id
    await env.feed(env.upd.message(HUMAN, "много", reply_to_bot=prompt_id))
    assert env.sent[-1] == texts.BALANCE_BAD_AMOUNT
    prompt_id = env.bot.session.last_message_id
    await env.feed(env.upd.message(HUMAN, "1,5к", reply_to_bot=prompt_id))
    question = env.bot.session.visible()[-1]
    assert f"у вас 1{NBSP}500 RUB" in question.text
    await press(env, question, texts.BTN_CANCEL)
    assert env.sent[-1] == texts.RECONCILE_CANCELLED
    assert await env.txs() == []
    assert await balance(env, space) == 0
    # «1,5к» разобрано без LLM; «много» — не число, его пробовала разобрать модель
    assert [c["text"] for c in env.llm.calls] == ["много"]


async def test_matching_balance(env):
    await env.onboard(HUMAN)
    await income(env, 1000)
    await ask(env, "баланс 1000", 1000)
    assert env.sent[-1] == texts.BALANCE_MATCHES


async def rates(env: Env) -> None:
    """1 USD = 80 RUB = 50 EGP: 200 USD = 16 000 RUB, 200 EGP = 320 RUB."""
    for quote, rate in (("USD", "1"), ("RUB", "80"), ("EGP", "50")):
        env.session.add(CurrencyRate(base="USD", quote=quote, rate=Decimal(rate),
                                     rate_date=date(2026, 1, 1), source="test"))  # fmt: skip
    await env.session.commit()


SEVERAL = [
    "Вы назвали:",
    "• 60 RUB",
    f"• 200 USD ≈ 16{NBSP}000 RUB",
    "• 200 EGP ≈ 320 RUB",
    f"Всего 16{NBSP}380 RUB по курсу на сегодня.",
    "",
    f"В боте 0 RUB, у вас 16{NBSP}380 RUB — на 16{NBSP}380 RUB больше.",
]


async def test_balance_in_several_currencies(env):
    """«60 рублей + 200 баксов + 200 египетских фунтов» — каждая сумма по курсу, итог сложен."""
    space = await env.onboard(HUMAN)
    await rates(env)
    text = "у меня 60 рублей + 200 баксов + 200 египетских фунтов"
    env.llm.answer(text, intent="set_balance", multiple_records=True, balance_parts=[
        {"amount": 60, "currency": "RUB"}, {"amount": 200, "currency": "USD"},
        {"amount": 200, "currency": "EGP"},
    ])  # fmt: skip
    await env.feed(env.upd.message(HUMAN, text))
    question = env.bot.session.visible()[-1]
    assert question.text.splitlines()[: len(SEVERAL)] == SEVERAL
    await press(env, question, texts.BTN_ADJUST_ONLY)
    assert await balance(env, space) == Decimal("16380.00")


async def test_balance_command_with_currency_codes_needs_no_llm(env):
    await env.onboard(HUMAN)
    await rates(env)
    await env.feed(env.upd.message(HUMAN, "/balance 60 + 200$ + 200 EGP"))
    assert env.bot.session.visible()[-1].text.splitlines()[: len(SEVERAL)] == SEVERAL
    assert env.llm.calls == []


async def test_balance_answer_in_words_goes_to_llm(env):
    """Ответ на «Сколько денег у вас сейчас?» словами — модель с этим вопросом в диалоге."""
    await env.onboard(HUMAN)
    await rates(env)
    await env.feed(env.upd.message(HUMAN, "/balance"))
    prompt_id = env.bot.session.last_message_id
    answer = "60 рублей и 200 баксов"
    env.llm.answer(answer, intent="set_balance", balance_parts=[
        {"amount": 60, "currency": "RUB"}, {"amount": 200, "currency": "USD"},
    ])  # fmt: skip
    await env.feed(env.upd.message(HUMAN, answer, reply_to_bot=prompt_id))
    assert env.bot.session.visible()[-1].text.splitlines()[:4] == [
        "Вы назвали:", "• 60 RUB", f"• 200 USD ≈ 16{NBSP}000 RUB",
        f"Всего 16{NBSP}060 RUB по курсу на сегодня.",
    ]  # fmt: skip
    assert texts.BALANCE_PROMPT in env.llm.calls[-1]["system"]


async def test_balance_with_unknown_currency(env):
    await env.onboard(HUMAN)
    await env.feed(env.upd.message(HUMAN, "/balance 200 XYZ"))
    assert env.sent[-1] == texts.unknown_currency("XYZ")
