"""Группы с топиками: выбор рабочего топика, фильтр, ответы в топик (SPEC 14.2)."""

import pytest
from aiogram.methods import SendMessage
from aiogram.types import Chat, User
from sqlalchemy import select

from catcash.bot import sending
from catcash.bot.app import build_dispatcher
from catcash.bot.callback_data import TopicCb
from catcash.config import Settings
from catcash.db.models import InboundMessage, Space, Transaction
from catcash.i18n import ru as texts
from tests.fakes import FakeLLM, UpdateFactory, make_bot

HUMAN = User(id=111, is_bot=False, first_name="Герман", language_code="ru")
FORUM = Chat(id=-1001234567890, type="supergroup", title="Семья", is_forum=True)
PLAIN = Chat(id=-1001234567890, type="supergroup", title="Семья")  # топики выключены


class Env:
    def __init__(self, sessionmaker, session):
        self.llm = FakeLLM()
        self.sessionmaker = sessionmaker
        self.session = session
        self.dp = build_dispatcher(
            sessionmaker, Settings(bot_token="42:TEST", database_url="x"), self.llm
        )
        self.bot = make_bot()
        self.upd = UpdateFactory()
        self.llm.answer("такси 1200", intent="expense", amount=1200, category="Транспорт")

    @property
    def requests(self) -> list[SendMessage]:
        return self.bot.session.of(SendMessage)

    def clear(self) -> None:
        self.bot.session.requests.clear()

    async def feed(self, update) -> None:
        await self.dp.feed_update(self.bot, update)

    def in_topic(self, text: str, topic: int, chat: Chat = FORUM):
        return self.upd.message(
            HUMAN, text, chat=chat, message_thread_id=topic, is_topic_message=True
        )

    def in_general(self, text: str):
        return self.upd.message(HUMAN, text, chat=FORUM)

    async def space(self) -> Space:
        result = await self.session.scalars(
            select(Space)
            .where(Space.telegram_chat_id == FORUM.id)
            .execution_options(populate_existing=True)
        )
        return result.one()

    async def txs(self) -> list[Transaction]:
        return list(await self.session.scalars(select(Transaction)))

    async def inbound_count(self) -> int:
        return len(list(await self.session.scalars(select(InboundMessage))))


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def test_bot_added_to_forum_asks_for_topic(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))

    welcome, ask = env.requests
    assert "веду общий бюджет этого чата" in welcome.text and welcome.message_thread_id is None
    assert ask.text == texts.TOPIC_ASK and ask.message_thread_id is None  # в General
    assert ask.reply_markup.inline_keyboard[0][0].text == texts.BTN_TOPIC_HERE
    assert (await env.space()).topic_id is None


async def test_unbound_forum_ignores_messages_and_asks_once(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    env.clear()

    await env.feed(env.in_topic("такси 1200", 7))
    await env.feed(env.in_topic("такси 1200", 9))

    [ask] = env.requests  # вторая просьба — не раньше чем через 10 минут
    assert ask.text == texts.TOPIC_ASK and ask.message_thread_id == 7
    assert await env.txs() == [] and await env.inbound_count() == 0


async def test_set_topic_then_only_that_topic_is_read(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    await env.feed(env.in_topic("/set_topic", 7))
    assert (await env.space()).topic_id == 7
    assert env.requests[-1].text == texts.TOPIC_BOUND
    assert env.requests[-1].message_thread_id == 7
    env.clear()

    await env.feed(env.in_topic("такси 1200", 9))  # чужой топик — молча
    await env.feed(env.in_general("такси 1200"))
    await env.feed(env.in_topic("/budget", 9))
    assert env.requests == [] and await env.inbound_count() == 0

    await env.feed(env.in_topic("такси 1200", 7))
    [card] = env.bot.session.visible()  # «Записываю…» в топике 7, правкой стало карточкой
    assert card.message_thread_id == 7 and card.text.startswith("✅")
    assert len(await env.txs()) == 1

    await env.feed(env.in_topic("/budget", 7))  # ответ команды — тоже в топик
    assert env.requests[-1].message_thread_id == 7


async def test_move_to_another_topic(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    await env.feed(env.in_topic("/set_topic", 7))
    await env.feed(env.in_topic("/set_topic", 9))  # /set_topic проходит фильтр из любого топика

    assert (await env.space()).topic_id == 9
    env.clear()
    await env.feed(env.in_topic("такси 1200", 7))
    assert env.requests == []


async def test_general_topic(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    await env.feed(env.in_general("/set_topic"))
    assert (await env.space()).topic_id == 1
    assert env.requests[-1].message_thread_id is None  # в General — без message_thread_id
    env.clear()

    # ответ на сообщение в General: message_thread_id заполнен, но is_topic_message нет
    await env.feed(env.upd.message(HUMAN, "такси 1200", chat=FORUM, message_thread_id=150))
    [card] = env.requests
    assert card.message_thread_id is None

    env.clear()
    await env.feed(env.in_topic("такси 1200", 7))
    assert env.requests == []


async def test_bind_by_link(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    env.clear()

    await env.feed(env.in_general("https://t.me/c/9999999999/7"))
    assert env.requests[-1].text == texts.TOPIC_LINK_OTHER_CHAT
    assert (await env.space()).topic_id is None

    env.bot.session.missing_threads.add(8)
    await env.feed(env.in_general("https://t.me/c/1234567890/8"))
    assert env.requests[-1].text == texts.TOPIC_NOT_FOUND
    assert (await env.space()).topic_id is None

    await env.feed(env.in_general("https://t.me/c/1234567890/7/150"))
    assert env.requests[-1].text == texts.TOPIC_BOUND
    assert env.requests[-1].message_thread_id == 7
    assert (await env.space()).topic_id == 7
    assert await env.inbound_count() == 0  # ссылка — не запись


async def test_bind_by_button(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    data = TopicCb().pack()
    await env.feed(
        env.upd.callback(HUMAN, data, chat=FORUM, message_thread_id=5, is_topic_message=True)
    )

    assert (await env.space()).topic_id == 5
    assert env.requests[-1].text == texts.TOPIC_BOUND
    assert env.requests[-1].message_thread_id == 5


async def test_topics_turned_off_works_as_plain_group(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    await env.feed(env.in_topic("/set_topic", 7))
    env.clear()

    await env.feed(env.upd.message(HUMAN, "такси 1200", chat=PLAIN))

    assert (await env.space()).topic_id is None
    [card] = env.requests
    assert card.message_thread_id is None and len(await env.txs()) == 1


async def test_plain_group_unchanged(env):
    group = Chat(id=-500, type="group", title="Семья")
    await env.feed(env.upd.my_chat_member(HUMAN, group, "left", "member"))
    [welcome] = env.requests
    assert "веду общий бюджет этого чата" in welcome.text
    env.clear()

    await env.feed(env.upd.message(HUMAN, "такси 1200", chat=group))
    [card] = env.requests
    assert card.message_thread_id is None and len(await env.txs()) == 1

    await env.feed(env.upd.message(HUMAN, "/set_topic", chat=group))
    assert env.requests[-1].text == texts.TOPIC_NO_FORUM


async def test_send_falls_back_when_topic_is_gone(env):
    await env.feed(env.upd.my_chat_member(HUMAN, FORUM, "left", "member"))
    await env.feed(env.in_topic("/set_topic", 7))
    env.bot.session.missing_threads.add(7)  # топик удалили
    env.clear()

    await sending.send(env.bot, await env.space(), FORUM.id, "итог месяца")

    [sent] = env.requests
    assert sent.text == "итог месяца" and sent.message_thread_id is None
