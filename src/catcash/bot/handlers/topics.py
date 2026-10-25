"""Рабочий топик группы с топиками: /set_topic, ссылка на топик, кнопка (SPEC 14.2)."""

import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot.callback_data import TopicCb
from catcash.bot.filters import TopicLinkFilter
from catcash.db.models import Space
from catcash.services import spaces, topics
from catcash.services.topics import TopicLink

log = logging.getLogger(__name__)


def _thread(message: Message) -> int:
    return topics.thread_of_message(message.is_topic_message, message.message_thread_id)


async def _bind(bot: Bot, session: AsyncSession, space: Space, chat_id: int, topic_id: int) -> bool:
    """Подтверждение уходит в сам топик; если Telegram его не принял — топик не сохраняем."""
    try:
        await bot.send_message(
            chat_id,
            i18n.get(space.language).TOPIC_BOUND,
            message_thread_id=topics.send_thread(topic_id),
        )
    except TelegramBadRequest:
        return False
    await spaces.set_topic(session, space, topic_id)
    log.info("topic bound", extra={"space_id": space.id, "topic_id": topic_id})
    return True


async def cmd_set_topic(
    message: Message, session: AsyncSession, space: Space | None, bot: Bot, t: i18n.Texts
) -> None:
    """Учёт — в топике, где написана команда (из General — в General)."""
    if space is None or space.type != "family":
        await message.answer(t.TOPIC_GROUP_ONLY)
        return
    if not message.chat.is_forum:
        await message.answer(t.TOPIC_NO_FORUM)
        return
    if not await _bind(bot, session, space, message.chat.id, _thread(message)):
        await message.answer(t.TOPIC_NOT_FOUND)


async def on_topic_link(
    message: Message,
    link: TopicLink,
    session: AsyncSession,
    space: Space | None,
    bot: Bot,
    t: i18n.Texts,
) -> None:
    """Ссылка вида t.me/c/<id>/<топик> или t.me/<username>/<топик>."""
    if space is None or space.type != "family":
        return
    if not topics.link_matches_chat(link, message.chat.id, message.chat.username):
        await message.answer(t.TOPIC_LINK_OTHER_CHAT)
        return
    if not await _bind(bot, session, space, message.chat.id, link.topic_id):
        await message.answer(t.TOPIC_NOT_FOUND)


async def on_topic_button(
    query: CallbackQuery, session: AsyncSession, space: Space | None, bot: Bot, t: i18n.Texts
) -> None:
    """Кнопка под просьбой выбрать топик: учёт — в топике этого сообщения."""
    message = query.message if isinstance(query.message, Message) else None
    if space is None or space.type != "family" or message is None or not message.chat.is_forum:
        await query.answer()
        return
    if not await _bind(bot, session, space, message.chat.id, _thread(message)):
        await query.answer(t.TOPIC_NOT_FOUND, show_alert=True)
        return
    await query.answer()
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        pass


def create_router() -> Router:
    router = Router(name="topics")
    router.message.register(cmd_set_topic, Command("set_topic"))
    router.message.register(on_topic_link, TopicLinkFilter())
    router.callback_query.register(on_topic_button, TopicCb.filter())
    return router
