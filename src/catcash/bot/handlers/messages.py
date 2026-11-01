"""Свободный текст → запись или переспрос (SPEC 8.3)."""

from aiogram import Bot, F, Router
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import menu, pipeline
from catcash.db.models import Space, User
from catcash.i18n import Texts


def _reply_to(message: Message) -> int | None:
    """id сообщения, на которое ответили reply-ем: вдруг это переспрос бота (SPEC 8.3)."""
    return message.reply_to_message.message_id if message.reply_to_message else None


async def on_text(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: pipeline.Deps,
    t: Texts,
) -> None:
    if space is None or message.text is None:
        return
    await pipeline.handle_message(
        bot,
        session,
        deps,
        space,
        user,
        chat_id=message.chat.id,
        message_id=message.message_id,
        text=message.text,
        sent_at=message.date,
        reply_to_message_id=_reply_to(message),
    )
    await menu.hide_stale_keyboard(message, bot, session, user, t)


async def on_voice(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: pipeline.Deps,
    t: Texts,
) -> None:
    if space is None or message.voice is None:
        return
    await pipeline.handle_voice(
        bot,
        session,
        deps,
        space,
        user,
        chat_id=message.chat.id,
        message_id=message.message_id,
        file_id=message.voice.file_id,
        duration=message.voice.duration,
        sent_at=message.date,
        reply_to_message_id=_reply_to(message),
    )
    await menu.hide_stale_keyboard(message, bot, session, user, t)


def create_router() -> Router:
    router = Router(name="messages")
    router.message.register(on_text, F.text, ~F.text.startswith("/"))
    router.message.register(on_voice, F.voice)
    return router
