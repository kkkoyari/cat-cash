"""Правка записей: reply на карточку и редактирование исходного сообщения (SPEC 7.6, 8.6)."""

from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Filter
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import pipeline
from catcash.db.models import BudgetAllocation, Space, Transaction, User
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import transactions as transactions_repo


class ReplyToCard(Filter):
    """Сообщение — reply на карточку бота с живой записью или добавкой; кладёт её в `record`."""

    async def __call__(
        self, message: Message, session: AsyncSession, bot: Bot, space: Space | None = None
    ) -> bool | dict[str, Any]:
        reply = message.reply_to_message
        if space is None or reply is None or reply.from_user is None:
            return False
        if reply.from_user.id != bot.id:
            return False
        record: Transaction | BudgetAllocation | None = await transactions_repo.get_by_bot_message(
            session, space.id, message.chat.id, reply.message_id
        )
        if record is None:
            record = await budgets_repo.get_allocation_by_bot_message(
                session, space.id, message.chat.id, reply.message_id
            )
        return {"record": record} if record is not None else False


async def on_correction(
    message: Message,
    record: Transaction | BudgetAllocation,
    session: AsyncSession,
    user: User,
    space: Space,
    bot: Bot,
    deps: pipeline.Deps,
) -> None:
    await pipeline.handle_correction(
        bot,
        session,
        deps,
        space,
        user,
        record,
        chat_id=message.chat.id,
        message_id=message.message_id,
        text=message.text or "",
    )


async def on_voice_correction(
    message: Message,
    record: Transaction | BudgetAllocation,
    session: AsyncSession,
    user: User,
    space: Space,
    bot: Bot,
    deps: pipeline.Deps,
) -> None:
    """Голосовой ответ на карточку — тоже правка, а не новая запись (specs/v2 В7)."""
    assert message.voice is not None
    await pipeline.handle_correction(
        bot,
        session,
        deps,
        space,
        user,
        record,
        chat_id=message.chat.id,
        message_id=message.message_id,
        text="",
        voice_file_id=message.voice.file_id,
        duration=message.voice.duration,
    )


async def on_edited(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: pipeline.Deps,
) -> None:
    if space is None or message.text is None:
        return
    await pipeline.handle_edited(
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
    router = Router(name="edits")
    router.message.register(on_correction, F.text, ~F.text.startswith("/"), ReplyToCard())
    router.message.register(on_voice_correction, F.voice, ReplyToCard())
    router.edited_message.register(on_edited, F.text, ~F.text.startswith("/"))
    return router
