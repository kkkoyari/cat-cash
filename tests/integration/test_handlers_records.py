"""Этап 2: запись расходов и доходов, правка, удаление, доразбор (SPEC 7, 8.3–8.6)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
)
from aiogram.types import Chat, User, Voice
from sqlalchemy import func, select

from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import TxCb
from catcash.bot.pipeline import Deps
from catcash.config import Settings
from catcash.db.models import BudgetPeriod, Category, InboundMessage, Space, Transaction
from catcash.i18n import ru as texts
from catcash.scheduler import jobs
from catcash.services import context, spaces, timeutil
from catcash.services.spaces import SpaceDefaults
from tests.fakes import FakeLLM, UpdateFactory, make_bot

NBSP = " "
HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
OTHER = User(id=222, is_bot=False, first_name="Вика", language_code="ru")
GROUP = Chat(id=-500, type="group", title="Семья")
DEFAULTS = SpaceDefaults("RUB", "Europe/Moscow")


class Env:
    def __init__(self, sessionmaker, session):
        self.settings = Settings(
            bot_token="42:TEST", database_url="unused", llm_retry_max_attempts=3
        )
        self.llm = FakeLLM()
        self.sessionmaker = sessionmaker
        self.session = session
        self.dp = build_dispatcher(sessionmaker, self.settings, self.llm)
        self.bot = make_bot()
        self.upd = UpdateFactory()

    @property
    def sent(self):
        return self.bot.session.sent_texts()

    async def feed(self, update):
        await self.dp.feed_update(self.bot, update)

    async def onboard(self, tg_user: User) -> Space:
        async with self.sessionmaker() as s:
            user = await context.upsert_user(
                s, context.TelegramUser(tg_user.id, tg_user.first_name, None, "ru"), DEFAULTS
            )
            space, _ = await spaces.ensure_personal_space(s, user, DEFAULTS, datetime.now(UTC))
            await s.commit()
            return space

    async def txs(self) -> list[Transaction]:
        result = await self.session.scalars(
            select(Transaction).order_by(Transaction.id).execution_options(populate_existing=True)
        )
        return list(result)

    async def inbound(self) -> list[InboundMessage]:
        result = await self.session.scalars(
            select(InboundMessage)
            .order_by(InboundMessage.id)
            .execution_options(populate_existing=True)
        )
        return list(result)


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def test_expense_saved_with_card(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт", note="такси")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))

    assert env.sent == [f"✅ 1{NBSP}200 RUB · 🚕 Транспорт · «такси»\nсегодня — Герман"]
    [tx] = await env.txs()
    assert (tx.type, tx.original_amount, tx.base_amount, tx.exchange_rate) == (
        "EXPENSE", Decimal("1200.00"), Decimal("1200.00"), Decimal("1"),
    )  # fmt: skip
    assert tx.bot_message_id is not None and tx.raw_text == "такси 1200"
    [inbound] = await env.inbound()
    assert (inbound.status, inbound.result_kind, inbound.latency_ms) == ("parsed", "transaction", 7)
    assert inbound.llm_response["amount"] == 1200
    # в промпт ушли категории спейса как enum
    assert "Транспорт" in env.llm.calls[0]["schema"]["properties"]["category"]["anyOf"][0]["enum"]


async def test_redelivery_does_not_duplicate(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    update = env.upd.message(HUMAN, "такси 1200")
    await env.feed(update)
    await env.feed(update)
    assert len(await env.txs()) == 1
    assert len(env.sent) == 1


async def test_income_card_shows_balance(env):
    await env.onboard(HUMAN)
    env.llm.answer("+50000 зарплата", intent="income", amount=50000, category="Зарплата",
                   note="зарплата")  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "+50000 зарплата"))
    assert env.sent[-1].splitlines() == [
        f"💰 Доход 50{NBSP}000 RUB · 💼 Зарплата · «зарплата»",
        "сегодня — Герман",
        f"Баланс: 50{NBSP}000 RUB",
    ]


@pytest.mark.parametrize(
    ("text", "answer", "reply", "kind"),
    [
        ("кофе", dict(intent="unclear", clarification="Сколько стоил кофе?"),
         "Сколько стоил кофе?", "unclear"),
        ("хлеб 80, молоко 120", dict(intent="expense", amount=80, multiple_records=True),
         texts.MULTIPLE, "multiple"),  # делитель не вернул ни одной записи
        ("50 лари хинкали", dict(intent="expense", amount=50, currency="GEL"),
         None, "unclear"),
        ("сколько я потратил?", dict(intent="question", query={"metric": "sum"}),
         "За этот период ничего не нашёл", "question"),
    ],
)  # fmt: skip
async def test_no_record_outcomes(env, text, answer, reply, kind):
    await env.onboard(HUMAN)
    env.llm.answer(text, **answer)
    if answer.get("multiple_records"):
        env.llm.splits[text] = []
    await env.feed(env.upd.message(HUMAN, text))
    assert await env.txs() == []
    if reply:
        assert env.sent == [reply]
    [inbound] = await env.inbound()
    assert inbound.result_kind == kind


async def test_too_long_message_skips_llm(env):
    await env.onboard(HUMAN)
    await env.feed(env.upd.message(HUMAN, "а" * 501))
    assert env.sent == [texts.TOO_LONG]
    assert env.llm.calls == []


async def test_backdated_expense_creates_closed_period(env):
    space = await env.onboard(HUMAN)
    today = timeutil.local_date(datetime.now(UTC), "Europe/Moscow")
    first = today.replace(day=1)
    day = (first - timedelta(days=1)).replace(day=13)  # 13-е число прошлого месяца
    text = f"продукты 3400 {day:%d.%m}"
    env.llm.answer(text, intent="expense", amount=3400, category="Продукты", date=day.isoformat())
    await env.feed(env.upd.message(HUMAN, text))

    [tx] = await env.txs()
    assert tx.spent_at == timeutil.local_noon_utc(day, "Europe/Moscow")
    periods = list(
        await env.session.scalars(
            select(BudgetPeriod).where(BudgetPeriod.space_id == space.id).order_by(BudgetPeriod.id)
        )
    )
    assert [p.status for p in periods] == ["open", "closed"]
    assert periods[1].period_start <= tx.spent_at < periods[1].period_end


async def test_llm_failure_goes_pending_then_retry_succeeds(env):
    await env.onboard(HUMAN)
    env.llm.failing = True
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    assert env.sent == [texts.WAIT]
    [inbound] = await env.inbound()
    assert (inbound.status, inbound.attempts) == ("pending", 1)
    wait_id = inbound.reply_message_id
    assert wait_id is not None

    env.llm.failing = False
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт", note="такси")
    await jobs.llm_retry(env.bot, env.sessionmaker, Deps(env.llm, env.settings))

    [inbound] = await env.inbound()
    assert (inbound.status, inbound.attempts) == ("parsed", 2)
    assert len(await env.txs()) == 1
    assert env.sent[-1].startswith("✅")
    # «Разбор задерживается» правкой превратилось в карточку
    [tx] = await env.txs()
    assert tx.bot_message_id == wait_id and inbound.reply_message_id is None
    assert env.bot.session.of(DeleteMessage) == []


async def test_retry_gives_up_after_max_attempts(env):
    await env.onboard(HUMAN)
    env.llm.failing = True
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    deps = Deps(env.llm, env.settings)
    await jobs.llm_retry(env.bot, env.sessionmaker, deps)
    [inbound] = await env.inbound()
    assert (inbound.status, inbound.attempts) == ("pending", 2)
    await jobs.llm_retry(env.bot, env.sessionmaker, deps)
    [inbound] = await env.inbound()
    assert (inbound.status, inbound.attempts) == ("failed", 3)
    assert env.sent[-1] == texts.PARSE_FAILED
    await jobs.llm_retry(env.bot, env.sessionmaker, deps)  # failed больше не трогаем
    assert len(env.llm.calls) == 3


async def test_buttons_change_category_and_delete(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт", note="такси")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    [tx] = await env.txs()

    await env.feed(env.upd.callback(HUMAN, TxCb(action="edit", id=tx.id).pack()))
    [menu] = env.bot.session.of(EditMessageReplyMarkup)
    assert [b.text for row in menu.reply_markup.inline_keyboard for b in row] == [
        texts.BTN_EDIT_TYPE, texts.BTN_EDIT_CATEGORY, texts.BTN_EDIT_AMOUNT,
        texts.BTN_EDIT_CURRENCY, texts.BTN_DONE,
    ]  # fmt: skip
    await env.feed(env.upd.callback(HUMAN, TxCb(action="cats", id=tx.id).pack()))
    markup = env.bot.session.of(EditMessageReplyMarkup)[-1]
    buttons = [b.text for row in markup.reply_markup.inline_keyboard for b in row]
    assert buttons[0] == "🛒 Продукты" and buttons[-2:] == [
        texts.BTN_NEW_CATEGORY, texts.BTN_BACK_EDIT,
    ]  # fmt: skip

    cafe = await env.session.scalar(select(Category).where(Category.name == "Кафе и рестораны"))
    await env.feed(
        env.upd.callback(HUMAN, TxCb(action="cat", id=tx.id, category_id=cafe.id).pack())
    )
    [tx] = await env.txs()
    assert tx.category_id == cafe.id
    assert env.sent[-1].splitlines() == [
        f"✅ 1{NBSP}200 RUB · 🍽 Кафе и рестораны · «такси»",
        "сегодня — Герман",
        "✏ изменил(а) Герман",
    ]

    await env.feed(env.upd.callback(HUMAN, TxCb(action="del", id=tx.id).pack()))
    [tx] = await env.txs()
    assert tx.deleted_at is not None
    assert env.sent[-1] == "🗑 Удалено — Герман"


async def test_income_edit_button_offers_income_categories(env):
    await env.onboard(HUMAN)
    env.llm.answer("+50000", intent="income", amount=50000)
    await env.feed(env.upd.message(HUMAN, "+50000"))
    [tx] = await env.txs()
    await env.feed(env.upd.callback(HUMAN, TxCb(action="cats", id=tx.id).pack()))
    [markup] = env.bot.session.of(EditMessageReplyMarkup)
    buttons = [b.text for row in markup.reply_markup.inline_keyboard for b in row]
    assert buttons[0] == "💼 Зарплата" and "🛒 Продукты" not in buttons

    salary = await env.session.scalar(select(Category).where(Category.name == "Зарплата"))
    await env.feed(
        env.upd.callback(HUMAN, TxCb(action="cat", id=tx.id, category_id=salary.id).pack())
    )
    [tx] = await env.txs()
    assert tx.category_id == salary.id
    # расходная категория доходу не подходит
    food = await env.session.scalar(select(Category).where(Category.name == "Продукты"))
    await env.feed(
        env.upd.callback(HUMAN, TxCb(action="cat", id=tx.id, category_id=food.id).pack())
    )
    [tx] = await env.txs()
    assert tx.category_id == salary.id


async def test_foreign_record_button_is_rejected(env):
    await env.onboard(HUMAN)
    await env.onboard(OTHER)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    [tx] = await env.txs()
    # Чужой пользователь шлёт callback с id записи из чужого личного спейса
    await env.feed(env.upd.callback(OTHER, TxCb(action="del", id=tx.id).pack()))
    answer = env.bot.session.of(AnswerCallbackQuery)[-1]
    assert (answer.text, answer.show_alert) == (texts.NOT_YOUR_BUDGET, True)
    [tx] = await env.txs()
    assert tx.deleted_at is None


async def test_reply_correction_changes_amount(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт", note="такси")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    [tx] = await env.txs()
    env.llm.answer("не 1200, а 1100", intent="expense", amount=1100, category="Транспорт",
                   note="такси")  # fmt: skip
    await env.feed(env.upd.message(HUMAN, "не 1200, а 1100", reply_to_bot=tx.bot_message_id))

    [tx] = await env.txs()
    assert (tx.original_amount, tx.base_amount) == (Decimal("1100.00"), Decimal("1100.00"))
    assert env.sent[-1].startswith(f"✅ 1{NBSP}100 RUB")
    # исходная запись ушла в промпт правки
    assert '"amount": "1200.00"' in env.llm.calls[-1]["system"]
    assert len(await env.inbound()) == 1  # правка не создаёт входящих записей


async def test_reply_correction_cannot_change_type(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))
    [tx] = await env.txs()
    env.llm.answer("это был доход", intent="income", amount=1200)
    await env.feed(env.upd.message(HUMAN, "это был доход", reply_to_bot=tx.bot_message_id))
    assert env.sent[-1] == texts.TYPE_CHANGE
    [tx] = await env.txs()
    assert tx.type == "EXPENSE"


async def test_edited_message_updates_or_replaces_record(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    update = env.upd.message(HUMAN, "такси 1200")
    await env.feed(update)
    source_id = update.message.message_id

    env.llm.answer("такси 1500", intent="expense", amount=1500, category="Транспорт")
    await env.feed(env.upd.edited(HUMAN, source_id, "такси 1500"))
    [tx] = await env.txs()
    assert (tx.original_amount, tx.raw_text) == (Decimal("1500.00"), "такси 1500")

    env.llm.answer("+1500", intent="income", amount=1500)
    await env.feed(env.upd.edited(HUMAN, source_id, "+1500"))
    old, new = await env.txs()
    assert old.deleted_at is not None and (new.type, new.deleted_at) == ("INCOME", None)
    assert len(await env.inbound()) == 1

    env.llm.answer("такси", intent="unclear", clarification="Сколько?")
    await env.feed(env.upd.edited(HUMAN, source_id, "такси"))
    assert all(t.deleted_at is not None for t in await env.txs())
    assert env.sent[-1] == "Сколько?"


async def test_group_members_share_records(env):
    env.llm.answer("кино 900", intent="expense", amount=900, category="Развлечения")
    env.llm.answer("пицца 700", intent="expense", amount=700, category="Кафе и рестораны")
    await env.feed(env.upd.my_chat_member(HUMAN, GROUP, "left", "member"))
    await env.feed(env.upd.message(HUMAN, "кино 900", chat=GROUP))
    await env.feed(env.upd.message(OTHER, "пицца 700", chat=GROUP))

    family = await env.session.scalar(select(Space).where(Space.telegram_chat_id == GROUP.id))
    names_prompt = env.llm.calls[-1]["system"]
    assert "Участники: Герман, Вика." in names_prompt
    kino, pizza = await env.txs()
    assert {kino.space_id, pizza.space_id} == {family.id}

    # любой участник семьи может удалить чужую запись
    await env.feed(env.upd.callback(OTHER, TxCb(action="del", id=kino.id).pack(), chat=GROUP))
    kino, _ = await env.txs()
    assert kino.deleted_at is not None
    assert env.sent[-1] == "🗑 Удалено — Вика"
    sends = env.bot.session.of(SendMessage)
    assert all(s.chat_id == GROUP.id for s in sends)
    assert await env.session.scalar(select(func.count()).select_from(Space)) == 1


async def test_splitter_saves_each_record_with_card(env):
    await env.onboard(HUMAN)
    env.llm.answer_split(
        "хлеб 80, молоко 120, +500 кешбэк, кофе",
        {"intent": "expense", "amount": 80, "category": "Продукты", "note": "хлеб"},
        {"intent": "expense", "amount": 120, "category": "Продукты", "note": "молоко"},
        {"intent": "income", "amount": 500, "category": "Проценты и кэшбэк", "note": "кешбэк"},
        {"intent": "expense", "amount": None, "note": "кофе"},
    )
    await env.feed(env.upd.message(HUMAN, "хлеб 80, молоко 120, +500 кешбэк, кофе"))

    txs = await env.txs()
    assert [(t.type, t.original_amount) for t in txs] == [
        ("EXPENSE", Decimal("80.00")), ("EXPENSE", Decimal("120.00")),
        ("INCOME", Decimal("500.00")),
    ]  # fmt: skip
    assert len({t.bot_message_id for t in txs}) == 3
    assert env.sent[-1] == f"Не записала:\n• кофе: {texts.HOW_MUCH}"  # понятно, на что (В10)
    [inbound] = await env.inbound()
    assert (inbound.status, inbound.result_kind) == ("parsed", "multiple")


async def test_edit_split_message_into_single_record(env):
    await env.onboard(HUMAN)
    env.llm.answer_split(
        "хлеб 80, молоко 120",
        {"intent": "expense", "amount": 80, "category": "Продукты"},
        {"intent": "expense", "amount": 120, "category": "Продукты"},
    )
    update = env.upd.message(HUMAN, "хлеб 80, молоко 120")
    await env.feed(update)
    first, second = await env.txs()

    # правка reply-ем касается только своей карточки
    env.llm.answer("не 80, а 90", intent="expense", amount=90, category="Продукты")
    await env.feed(env.upd.message(HUMAN, "не 80, а 90", reply_to_bot=first.bot_message_id))
    first, second = await env.txs()
    assert (first.original_amount, second.original_amount) == (Decimal("90.00"), Decimal("120.00"))

    env.llm.answer("хлеб 80", intent="expense", amount=80, category="Продукты")
    await env.feed(env.upd.edited(HUMAN, update.message.message_id, "хлеб 80"))
    live = [t for t in await env.txs() if t.deleted_at is None]
    assert [t.original_amount for t in live] == [Decimal("80.00")]


async def test_voice_message_is_parsed_and_transcribed(env):
    await env.onboard(HUMAN)
    env.bot.session.files["v1"] = "такси 1200".encode()
    env.llm.answer("voice:такси 1200", intent="expense", amount=1200, category="Транспорт",
                   note="такси", transcript="Такси 1200")  # fmt: skip
    voice = Voice(file_id="v1", file_unique_id="v1", duration=3)
    await env.feed(env.upd.message(HUMAN, voice=voice))

    [tx] = await env.txs()
    assert (tx.original_amount, tx.raw_text) == (Decimal("1200.00"), "Такси 1200")
    [inbound] = await env.inbound()
    assert (inbound.input_kind, inbound.text, inbound.voice_file_id) == (
        "voice",
        "Такси 1200",
        "v1",
    )
    assert "transcript" in env.llm.calls[-1]["schema"]["properties"]


async def test_long_voice_is_rejected_and_failed_voice_is_retried(env):
    await env.onboard(HUMAN)
    long_voice = Voice(file_id="v2", file_unique_id="v2", duration=61)
    await env.feed(env.upd.message(HUMAN, voice=long_voice))
    assert env.sent == [texts.VOICE_TOO_LONG]

    env.bot.session.files["v3"] = "кофе 300".encode()
    await env.feed(
        env.upd.message(HUMAN, voice=Voice(file_id="v3", file_unique_id="v3", duration=2))
    )
    assert env.sent[-1] == texts.WAIT  # LLM не ответил — ждём доразбора
    env.llm.answer("voice:кофе 300", intent="expense", amount=300, category="Кафе и рестораны",
                   transcript="кофе 300")  # fmt: skip
    await jobs.llm_retry(env.bot, env.sessionmaker, Deps(env.llm, env.settings))
    [tx] = await env.txs()
    assert (tx.original_amount, tx.raw_text) == (Decimal("300.00"), "кофе 300")


async def test_spam_is_dropped_before_llm(sessionmaker, session):
    env = Env(sessionmaker, session)
    env.settings = Settings(bot_token="42:TEST", database_url="unused", rate_limit_messages=2)
    env.dp = build_dispatcher(sessionmaker, env.settings, env.llm)
    await env.onboard(HUMAN)
    for n in range(4):
        env.llm.answer(f"такси {n}", intent="expense", amount=n + 1, category="Транспорт")
        await env.feed(env.upd.message(HUMAN, f"такси {n}"))

    assert len(env.llm.calls) == 2  # третье и четвёртое до Gemini не дошли
    assert env.sent.count(texts.RATE_LIMITED) == 1  # предупреждение — одно
    assert len(await env.txs()) == 2
    assert len(await env.inbound()) == 2  # отброшенные не записываются


async def test_progress_message_turns_into_card(env):
    await env.onboard(HUMAN)
    env.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")
    await env.feed(env.upd.message(HUMAN, "такси 1200"))

    [progress] = env.bot.session.of(SendMessage)  # одно сообщение бота в чате
    assert progress.text == texts.PROGRESS
    assert progress.reply_parameters.message_id is not None
    [edit] = env.bot.session.of(EditMessageText)
    assert edit.text.startswith("✅") and edit.reply_markup is not None
    [tx] = await env.txs()
    assert tx.bot_message_id == env.bot.session.last_message_id
    [inbound] = await env.inbound()
    assert inbound.reply_message_id is None


async def test_progress_message_turns_into_clarification(env):
    await env.onboard(HUMAN)
    env.llm.answer("кофе", intent="unclear", clarification="Сколько?")
    await env.feed(env.upd.message(HUMAN, "кофе"))

    assert len(env.bot.session.of(SendMessage)) == 1  # только «Записываю…»
    [edit] = env.bot.session.of(EditMessageText)
    assert edit.text == "Сколько?"
    [inbound] = await env.inbound()
    assert inbound.clarification_message_id == edit.message_id


async def test_voice_progress_text(env):
    await env.onboard(HUMAN)
    env.bot.session.files["v9"] = "кофе 300".encode()
    env.llm.answer("voice:кофе 300", intent="expense", amount=300, category="Кафе и рестораны",
                   transcript="кофе 300")  # fmt: skip
    await env.feed(
        env.upd.message(HUMAN, voice=Voice(file_id="v9", file_unique_id="v9", duration=2))
    )
    assert env.bot.session.of(SendMessage)[0].text == texts.PROGRESS_VOICE
