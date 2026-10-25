"""Меню команд Telegram «/» на двух языках и уборка старой нижней клавиатуры (SPEC 16)."""

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    Message,
    ReplyKeyboardRemove,
)
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.db.models import User
from catcash.i18n import Texts
from catcash.repositories import users as users_repo

log = logging.getLogger(__name__)


def _commands(pairs: tuple[tuple[str, str], ...]) -> list[BotCommand]:
    return [BotCommand(command=name, description=text) for name, text in pairs]


async def setup_commands(bot: Bot) -> None:
    """При старте: меню «/» по-английски по умолчанию и по-русски для тех же language_code,
    по которым бот сам выбирает русский. После /lang в чате — меню на выбранном языке.
    """
    targets = [(None, i18n.get("en"))] + [(code, i18n.get("ru")) for code in i18n.RUSSIAN_CODES]
    try:
        for language_code, t in targets:
            await bot.set_my_commands(
                _commands(t.COMMANDS_PRIVATE),
                scope=BotCommandScopeAllPrivateChats(),
                language_code=language_code,
            )
            await bot.set_my_commands(
                _commands(t.COMMANDS_GROUP),
                scope=BotCommandScopeAllGroupChats(),
                language_code=language_code,
            )
    except TelegramAPIError:
        log.exception("bot commands not set")


async def set_chat_commands(bot: Bot, chat_id: int, chat_type: str, t: Texts) -> None:
    """Меню «/» этого чата — на языке, выбранном через /lang."""
    pairs = t.COMMANDS_PRIVATE if chat_type == "private" else t.COMMANDS_GROUP
    try:
        await bot.set_my_commands(_commands(pairs), scope=BotCommandScopeChat(chat_id=chat_id))
    except TelegramAPIError:
        log.warning("chat commands not set", extra={"chat_id": chat_id})


# --- нижняя клавиатура убрана (SPEC 16): у кого она осталась в клиенте — скрываем ---


async def remove_keyboard(session: AsyncSession, user: User) -> ReplyKeyboardRemove:
    """reply_markup для ответа без inline-кнопок: скрывает нижнюю клавиатуру; отметку снимаем."""
    if user.menu_language is not None:
        await users_repo.set_menu_language(session, user.id, None)
        user.menu_language = None
    return ReplyKeyboardRemove()


async def hide_stale_keyboard(
    message: Message, bot: Bot, session: AsyncSession, user: User, t: Texts
) -> None:
    """После ответа в личке (карточке не приложить — у неё inline-кнопки): если клавиатура
    у пользователя осталась, один раз убираем её коротким сообщением.
    """
    if message.chat.type == "private" and user.menu_language is not None:
        markup = await remove_keyboard(session, user)
        await bot.send_message(message.chat.id, t.KEYBOARD_REMOVED, reply_markup=markup)
