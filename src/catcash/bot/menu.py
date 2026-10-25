"""Нижнее меню в личке и меню команд Telegram «/» на двух языках (SPEC 16)."""

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot import keyboards
from catcash.db.models import User
from catcash.i18n import Texts
from catcash.repositories import users as users_repo

log = logging.getLogger(__name__)


async def send_with_menu(
    bot: Bot, session: AsyncSession, user: User, chat_id: int, text: str, t: Texts
) -> None:
    """Сообщение в личку с нижним меню на языке t; запоминаем, что меню у пользователя есть."""
    await bot.send_message(chat_id, text, reply_markup=keyboards.main_menu(t))
    await users_repo.set_menu_language(session, user.id, t.CODE)
    user.menu_language = t.CODE


async def ensure(bot: Bot, session: AsyncSession, user: User, chat_id: int, t: Texts) -> None:
    """Меню ещё не показано или на другом языке — присылаем один раз короткой подсказкой.

    Так меню появляется у тех, кто начал пользоваться ботом до него, без /start: карточку
    записи с ним не совместить — у неё своя inline-клавиатура.
    """
    if user.menu_language != t.CODE:
        await send_with_menu(bot, session, user, chat_id, t.MENU_HINT, t)


async def ensure_in_private(
    message: Message, bot: Bot, session: AsyncSession, user: User, t: Texts
) -> None:
    """После ответа в личке: меню тем, кто его ещё не видел (записи, /budget, /report)."""
    if message.chat.type == "private":
        await ensure(bot, session, user, message.chat.id, t)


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
