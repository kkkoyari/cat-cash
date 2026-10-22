"""Middlewares: сессия БД на апдейт и контекст пользователя/спейса (SPEC 8.1)."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ContentType
from aiogram.types import Chat, Message, TelegramObject
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot import texts
from catcash.config import Settings
from catcash.services import context
from catcash.services.spaces import SpaceDefaults

log = logging.getLogger(__name__)

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]

# Служебные сообщения не создают спейсов и не идут в обработку записей.
SERVICE_CONTENT_TYPES = {
    ContentType.NEW_CHAT_MEMBERS,
    ContentType.LEFT_CHAT_MEMBER,
    ContentType.NEW_CHAT_TITLE,
    ContentType.NEW_CHAT_PHOTO,
    ContentType.DELETE_CHAT_PHOTO,
    ContentType.GROUP_CHAT_CREATED,
    ContentType.SUPERGROUP_CHAT_CREATED,
    ContentType.CHANNEL_CHAT_CREATED,
    ContentType.MESSAGE_AUTO_DELETE_TIMER_CHANGED,
    ContentType.PINNED_MESSAGE,
    ContentType.VIDEO_CHAT_STARTED,
    ContentType.VIDEO_CHAT_ENDED,
    ContentType.VIDEO_CHAT_SCHEDULED,
    ContentType.VIDEO_CHAT_PARTICIPANTS_INVITED,
    ContentType.FORUM_TOPIC_CREATED,
    ContentType.FORUM_TOPIC_EDITED,
    ContentType.FORUM_TOPIC_CLOSED,
    ContentType.FORUM_TOPIC_REOPENED,
}
MIGRATION_CONTENT_TYPES = {ContentType.MIGRATE_TO_CHAT_ID, ContentType.MIGRATE_FROM_CHAT_ID}


def defaults_from(settings: Settings) -> SpaceDefaults:
    return SpaceDefaults(settings.default_currency, settings.default_timezone)


def to_telegram_user(user: TgUser) -> context.TelegramUser:
    return context.TelegramUser(user.id, user.first_name, user.username, user.language_code)


class DbSessionMiddleware(BaseMiddleware):
    """Одна сессия и одна транзакция БД на апдейт; коммит после успешного хендлера."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sessionmaker = sessionmaker

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        async with self.sessionmaker() as session:
            data["session"] = session
            result = await handler(event, data)
            await session.commit()
            return result


class ContextMiddleware(BaseMiddleware):
    """Для message / edited_message / callback_query кладёт в data `user` и `space`."""

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        chat: Chat | None = data.get("event_chat")
        if tg_user is None or tg_user.is_bot or chat is None:
            return None
        session: AsyncSession = data["session"]
        settings: Settings = data["settings"]
        defaults = defaults_from(settings)

        if isinstance(event, Message):
            if event.content_type in MIGRATION_CONTENT_TYPES:
                data["user"] = await context.upsert_user(
                    session, to_telegram_user(tg_user), defaults
                )
                data["space"] = None
                return await handler(event, data)
            if event.content_type in SERVICE_CONTENT_TYPES:
                return None

        ctx = await context.resolve(
            session,
            tg_user=to_telegram_user(tg_user),
            chat_id=chat.id,
            chat_type=chat.type,
            chat_title=chat.title,
            defaults=defaults,
            now=datetime.now(UTC),
        )
        if ctx is None:
            return None
        if ctx.space_created and ctx.space is not None:
            log.info("family space created from message", extra={"space_id": ctx.space.id})
            bot: Bot = data["bot"]
            await bot.send_message(chat.id, texts.GROUP_WELCOME)
        data["user"] = ctx.user
        data["space"] = ctx.space
        return await handler(event, data)
