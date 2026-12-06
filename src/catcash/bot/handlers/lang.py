"""Язык бота (SPEC 16): /lang, выбор кнопкой, переключение в онбординге и из нижнего меню."""

import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Chat, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot import keyboards, menu, sending
from catcash.bot.callback_data import LangCb
from catcash.bot.handlers.start import confirm_text
from catcash.db.models import Space, User
from catcash.i18n import Texts
from catcash.services import spaces

log = logging.getLogger(__name__)


async def switch(
    bot: Bot, session: AsyncSession, user: User, space: Space | None, chat: Chat, code: str
) -> None:
    """В личке — язык пользователя и его личного спейса, в группе — язык спейса группы.

    Подтверждение — уже на новом языке.
    """
    if chat.type == "private":
        change = await spaces.set_user_language(session, user, space, code)
    elif space is not None:
        change = await spaces.set_language(session, space, code)
    else:
        return
    t = i18n.get(code)
    text = t.LANGUAGE_SET
    if change is not None and change.renamed:
        text += "\n" + t.LANGUAGE_CATEGORIES_RENAMED
    if chat.type == "private":
        await bot.send_message(
            chat.id, text, reply_markup=await menu.remove_keyboard(session, user)
        )
    else:
        assert space is not None
        await sending.send(bot, space, chat.id, text)
    await menu.set_chat_commands(bot, chat.id, chat.type, t)
    log.info("language changed", extra={"user_id": user.id, "language": code})


async def cmd_lang(message: Message, t: Texts) -> None:
    await message.answer(t.CHOOSE_LANGUAGE, reply_markup=keyboards.language_choice())


async def on_lang(
    query: CallbackQuery,
    callback_data: LangCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    message = query.message if isinstance(query.message, Message) else None
    if callback_data.code not in i18n.LANGUAGES or message is None:
        await query.answer()
        return
    await query.answer()
    if callback_data.onboarding:
        # первое сообщение онбординга перерисовываем на новом языке и продолжаем онбординг;
        # в группе язык — у спейса группы, личный язык нажавшего не меняется (specs/v2 В22)
        if message.chat.type == "private":
            await spaces.set_user_language(session, user, space, callback_data.code)
        elif space is not None:
            await spaces.set_language(session, space, callback_data.code)
        t = i18n.get(callback_data.code)
        try:
            if space is not None:
                await message.edit_text(
                    confirm_text(space, t), reply_markup=keyboards.onboarding_confirm(t)
                )
        except TelegramAPIError:
            pass
        await menu.set_chat_commands(bot, message.chat.id, message.chat.type, t)
        return
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        pass
    await switch(bot, session, user, space, message.chat, callback_data.code)


def create_router() -> Router:
    router = Router(name="lang")
    router.message.register(cmd_lang, Command("lang"))
    router.callback_query.register(on_lang, LangCb.filter())
    return router
