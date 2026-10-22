"""Свободный текст → запись или переспрос (SPEC 8.3)."""

from aiogram import Bot, F, Router
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import pipeline
from catcash.db.models import Space, User


async def on_text(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: pipeline.Deps,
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
    )


def create_router() -> Router:
    router = Router(name="messages")
    router.message.register(on_text, F.text, ~F.text.startswith("/"))
    return router
