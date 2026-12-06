"""Ответ на переспрос разбирается вместе с исходным сообщением (SPEC 8.3)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update

from catcash.db.models import InboundMessage
from catcash.i18n import ru as texts
from tests.integration.test_handlers_records import GROUP, HUMAN, OTHER, Env

QUESTION = "Это долг, записать как доход?"


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def ask(env: Env, text: str = "Саня одолжил 20 долларов", *, chat=None) -> int:
    """Сообщение, на которое бот переспрашивает; возвращает id сообщения-переспроса."""
    env.llm.answer(text, intent="unclear", clarification=QUESTION)
    await env.feed(env.upd.message(HUMAN, text, chat=chat))
    assert env.sent[-1] == QUESTION
    return env.bot.session.last_message_id


async def test_reply_to_clarification_is_parsed_with_context(env):
    await env.onboard(HUMAN)
    question_id = await ask(env)
    env.llm.answer("да", intent="income", amount=20, note="долг Сани")
    await env.feed(env.upd.message(HUMAN, "да", reply_to_bot=question_id))

    [tx] = await env.txs()
    assert (tx.type, tx.original_amount, tx.original_currency.strip()) == (
        "INCOME", Decimal("20.00"), "RUB",
    )  # fmt: skip
    assert tx.raw_text == "Саня одолжил 20 долларов / да"
    system = env.llm.calls[-1]["system"]
    assert 'Пользователь: "Саня одолжил 20 долларов"' in system
    assert f'Ты переспросил: "{QUESTION}"' in system
    first, answer = await env.inbound()
    assert (first.status, first.clarification) == ("unclear", QUESTION)
    assert first.clarification_message_id == question_id
    assert (answer.answers_inbound_id, answer.status, answer.clarification) == (
        first.id, "parsed", None,
    )  # fmt: skip


async def test_next_message_without_reply_answers_clarification(env):
    await env.onboard(HUMAN)
    await ask(env)
    env.llm.answer("да", intent="income", amount=20)
    await env.feed(env.upd.message(HUMAN, "да"))

    [tx] = await env.txs()
    assert tx.type == "INCOME"
    assert "Ты переспросил" in env.llm.calls[-1]["system"]


async def test_late_message_without_reply_is_a_new_message(env):
    await env.onboard(HUMAN)
    await ask(env)
    await env.session.execute(
        update(InboundMessage).values(
            message_sent_at=InboundMessage.message_sent_at - timedelta(minutes=16)
        )
    )
    await env.session.commit()
    env.llm.answer("да", intent="unclear", clarification="Что «да»?")
    await env.feed(env.upd.message(HUMAN, "да"))

    assert "Ты переспросил" not in env.llm.calls[-1]["system"]
    _, answer = await env.inbound()
    assert answer.answers_inbound_id is None


async def test_late_reply_still_answers_clarification(env):
    await env.onboard(HUMAN)
    question_id = await ask(env)
    await env.session.execute(
        update(InboundMessage).values(
            message_sent_at=InboundMessage.message_sent_at - timedelta(days=2)
        )
    )
    await env.session.commit()
    env.llm.answer("да", intent="income", amount=20)
    await env.feed(env.upd.message(HUMAN, "да", reply_to_bot=question_id))
    assert len(await env.txs()) == 1


async def test_clarification_chain_keeps_all_steps(env):
    await env.onboard(HUMAN)
    await ask(env, "кофе")
    env.llm.answer("нет, на работе", intent="unclear", clarification="Сколько стоил кофе?")
    await env.feed(env.upd.message(HUMAN, "нет, на работе"))
    env.llm.answer("300", intent="expense", amount=300, category="Кафе и рестораны")
    await env.feed(env.upd.message(HUMAN, "300"))

    [tx] = await env.txs()
    assert tx.raw_text == "кофе / нет, на работе / 300"
    system = env.llm.calls[-1]["system"]
    assert system.index('Пользователь: "кофе"') < system.index('Пользователь: "нет, на работе"')
    assert 'Ты переспросил: "Сколько стоил кофе?"' in system
    first, second, third = await env.inbound()
    assert (second.answers_inbound_id, third.answers_inbound_id) == (first.id, second.id)


async def test_other_member_answers_by_reply_for_the_author(env):
    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    question_id = await ask(env, chat=GROUP)
    env.llm.answer("да, это доход", intent="income", amount=20)
    await env.feed(env.upd.message(OTHER, "да, это доход", chat=GROUP, reply_to_bot=question_id))

    [tx] = await env.txs()
    first, answer = await env.inbound()
    assert answer.answers_inbound_id == first.id
    assert tx.user_id == first.user_id != answer.user_id  # запись — автора исходного сообщения
    assert "— Герман" in env.sent[-1]


async def test_other_member_message_without_reply_is_not_an_answer(env):
    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    await ask(env, chat=GROUP)
    env.llm.answer("пицца 700", intent="expense", amount=700, category="Кафе и рестораны")
    await env.feed(env.upd.message(OTHER, "пицца 700", chat=GROUP))

    assert "Ты переспросил" not in env.llm.calls[-1]["system"]
    [tx] = await env.txs()
    _, pizza = await env.inbound()
    assert pizza.answers_inbound_id is None
    assert (tx.user_id, tx.raw_text) == (pizza.user_id, "пицца 700")


async def test_edit_into_record_forgets_clarification(env):
    await env.onboard(HUMAN)
    update_ = env.upd.message(HUMAN, "кофе")
    env.llm.answer("кофе", intent="unclear", clarification="Сколько?")
    await env.feed(update_)
    env.llm.answer("кофе 300", intent="expense", amount=300, category="Кафе и рестораны")
    await env.feed(env.upd.edited(HUMAN, update_.message.message_id, "кофе 300"))

    [inbound] = await env.inbound()
    assert (inbound.status, inbound.clarification, inbound.clarification_message_id) == (
        "parsed", None, None,
    )  # fmt: skip
    # следующее сообщение — уже не ответ на переспрос
    env.llm.answer("такси 500", intent="expense", amount=500, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 500"))
    assert "Ты переспросил" not in env.llm.calls[-1]["system"]


async def test_type_buttons_answer_clarification(env):
    await env.onboard(HUMAN)
    text = "Саня одолжил 20 долларов"
    env.llm.answer(text, intent="unclear", clarification=QUESTION, clarification_kind="type")
    await env.feed(env.upd.message(HUMAN, text))
    question = env.bot.session.visible()[-1]
    assert question.text == QUESTION
    [[expense, income], [saving, debt]] = question.reply_markup.inline_keyboard
    assert (expense.text, income.text, saving.text, debt.text) == (
        texts.BTN_ANSWER_EXPENSE, texts.BTN_ANSWER_INCOME,
        texts.BTN_ANSWER_SAVING, texts.BTN_ANSWER_DEBT,
    )  # fmt: skip

    env.llm.answer(texts.BTN_ANSWER_INCOME, intent="income", amount=20)
    for _ in range(2):  # двойное нажатие
        press = env.upd.callback(HUMAN, income.callback_data, message_id=question.message_id)
        await env.feed(press)

    [tx] = await env.txs()
    assert tx.type == "INCOME"
    assert tx.raw_text == f"{text} / {texts.BTN_ANSWER_INCOME}"
    first, answer = await env.inbound()
    assert (answer.answers_inbound_id, answer.message_id) == (first.id, -question.message_id)
    assert len(env.llm.calls) == 2  # второе нажатие не разбирается заново


async def test_category_buttons_from_candidates(env):
    await env.onboard(HUMAN)
    env.llm.answer(
        "кино 500", intent="unclear", clarification="Какая категория?",
        clarification_kind="category", category_candidates=["Развлечения", "Нет такой", "Другое"],
    )  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "кино 500"))
    question = env.bot.session.visible()[-1]
    buttons = [b for row in question.reply_markup.inline_keyboard for b in row]
    assert [b.text.split(" ", 1)[-1] for b in buttons] == ["Развлечения", "Другое"]

    env.llm.answer(buttons[0].text.split(" ", 1)[-1], intent="expense", amount=500,
                   category="Развлечения")  # fmt: skip
    press = env.upd.callback(HUMAN, buttons[0].callback_data, message_id=question.message_id)
    await env.feed(press)
    [tx] = await env.txs()
    assert tx.original_amount == Decimal("500.00")


async def test_second_reply_to_answered_clarification_corrects_record(env):
    await env.onboard(HUMAN)
    question_id = await ask(env)
    env.llm.answer("да", intent="income", amount=20)
    await env.feed(env.upd.message(HUMAN, "да", reply_to_bot=question_id))
    [tx] = await env.txs()
    env.llm.answer("нет, 30", intent="income", amount=30)
    await env.feed(env.upd.message(HUMAN, "нет, 30", reply_to_bot=question_id))

    [tx] = await env.txs()
    assert tx.original_amount == Decimal("30.00")
    assert len(await env.inbound()) == 2  # правка не создаёт входящих записей


async def test_missing_amount_asks_how_much(env):
    await env.onboard(HUMAN)
    env.llm.answer("кофе", intent="expense", note="кофе", category="Кафе и рестораны")
    await env.feed(env.upd.message(HUMAN, "кофе"))
    assert env.sent[-1] == texts.HOW_MUCH
    env.llm.answer("300", intent="expense", amount=300, category="Кафе и рестораны")
    await env.feed(env.upd.message(HUMAN, "300"))
    [tx] = await env.txs()
    assert tx.raw_text == "кофе / 300"
