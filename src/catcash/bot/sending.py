"""Отправка в чат спейса: в группе с топиками — в рабочий топик (SPEC 14.2)."""

import logging
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, ReplyParameters

from catcash import i18n
from catcash.db.models import Space
from catcash.services import spaces

log = logging.getLogger(__name__)


def texts(space: Space) -> i18n.Texts:
    """Тексты на языке спейса: всё, что бот пишет в чат спейса (SPEC 16)."""
    return i18n.get(space.language)


def reply_to(message_id: int) -> ReplyParameters:
    """Отрицательный id — ответ кнопкой на переспрос (specs/v2 В10): отвечаем на сам переспрос."""
    return ReplyParameters(message_id=abs(message_id), allow_sending_without_reply=True)


def thread_for(space: Space, chat_id: int) -> int | None:
    """Топик только для чата самого спейса (личка, другие чаты — без топика)."""
    return spaces.thread_of(space) if chat_id == space.telegram_chat_id else None


async def send_to_thread(
    bot: Bot, chat_id: int, thread: int | None, text: str, **kwargs: Any
) -> Message:
    try:
        return await bot.send_message(chat_id, text, message_thread_id=thread, **kwargs)
    except TelegramBadRequest as exc:
        # топик удалили или в группе выключили топики — лучше в общий чат, чем никуда
        if thread is None or "thread" not in str(exc).lower():
            raise
        log.warning("topic unavailable, sent without it", extra={"chat_id": chat_id})
        return await bot.send_message(chat_id, text, **kwargs)


async def send(bot: Bot, space: Space, chat_id: int, text: str, **kwargs: Any) -> Message:
    return await send_to_thread(bot, chat_id, thread_for(space, chat_id), text, **kwargs)
