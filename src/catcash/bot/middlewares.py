"""Middlewares: сессия БД на апдейт и контекст пользователя/спейса (SPEC 8.1)."""

import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ContentType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Chat, Message, TelegramObject
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash import i18n
from catcash.bot import keyboards
from catcash.bot.callback_data import TopicCb
from catcash.config import Settings
from catcash.db.models import Space, User
from catcash.services import context, events, spaces, timeutil, topics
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

COMMAND_RE = re.compile(r"/([a-z_]{1,32})(?:@\w+)?(?:\s|$)")
CALLBACK_PART_RE = re.compile(r"[a-z_]{1,32}")

# Просьба выбрать топик — не чаще раза в 10 минут на группу, чтобы не спамить во все топики.
TOPIC_ASK_INTERVAL_SECONDS = 600


def defaults_from(settings: Settings) -> SpaceDefaults:
    return SpaceDefaults(settings.default_currency, settings.default_timezone)


def to_telegram_user(user: TgUser) -> context.TelegramUser:
    return context.TelegramUser(user.id, user.first_name, user.username, user.language_code)


def texts_for(user: User, space: Space | None, chat: Chat) -> i18n.Texts:
    """Язык ответа (SPEC 16): в группе — язык спейса, в личке — язык пользователя."""
    if chat.type != "private" and space is not None:
        return i18n.get(space.language)
    return i18n.get(user.language)


def _event_message(event: TelegramObject) -> Message | None:
    if isinstance(event, CallbackQuery):
        return event.message if isinstance(event.message, Message) else None
    return event if isinstance(event, Message) else None


def _is_topic_control(event: TelegramObject, unbound: bool) -> bool:
    """/set_topic и кнопка выбора топика работают из любого топика (так топик и меняют);
    ссылка на топик — из любого, пока топик не выбран.
    """
    if isinstance(event, CallbackQuery):
        return (event.data or "").split(":", 1)[0] == TopicCb.__prefix__
    if not isinstance(event, Message) or not event.text:
        return False
    command = event.text.split(maxsplit=1)[0].split("@", 1)[0].lower()
    return command == "/set_topic" or (unbound and topics.parse_link(event.text) is not None)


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

    def __init__(self) -> None:
        self._topic_asked: dict[int, float] = {}  # chat_id → когда просили выбрать топик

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
                data["t"] = i18n.get(data["user"].language)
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
        bot: Bot = data["bot"]
        message = _event_message(event)
        thread = (
            topics.thread_of_message(message.is_topic_message, message.message_thread_id)
            if chat.is_forum and message is not None
            else None
        )
        t = texts_for(ctx.user, ctx.space, chat)
        if ctx.space_created and ctx.space is not None:
            log.info("family space created from message", extra={"space_id": ctx.space.id})
            space = ctx.space
            offset = timeutil.utc_offset_label(space.timezone)
            await bot.send_message(  # «Всё верно?» с кнопками, как при добавлении (v2 В22)
                chat.id,
                t.group_confirm(space.base_currency, space.timezone, offset),
                message_thread_id=topics.send_thread(thread),
                reply_markup=keyboards.onboarding_confirm(t),
            )
        if ctx.space is not None and ctx.space.type == "family":
            if not await self._in_work_topic(event, chat, thread, ctx.space, session, bot):
                return None
        data["user"] = ctx.user
        data["space"] = ctx.space
        data["t"] = t
        return await handler(event, data)

    async def _in_work_topic(
        self,
        event: TelegramObject,
        chat: Chat,
        thread: int | None,
        space: Space,
        session: AsyncSession,
        bot: Bot,
    ) -> bool:
        """Группа с топиками: обрабатываем только рабочий топик, остальные молча игнорируем
        (SPEC 14.2). В обычной группе — всё как раньше.
        """
        if not chat.is_forum:
            if space.topic_id is not None:  # в группе выключили топики
                await spaces.set_topic(session, space, None)
                log.info("topics turned off, topic unbound", extra={"space_id": space.id})
            return True
        if space.topic_id is not None and thread == space.topic_id:
            return True
        if _is_topic_control(event, unbound=space.topic_id is None):
            return True
        if space.topic_id is None and thread is not None and isinstance(event, Message):
            await self._ask_topic(bot, chat.id, thread, i18n.get(space.language))
        return False

    async def _ask_topic(self, bot: Bot, chat_id: int, thread: int, t: i18n.Texts) -> None:
        now = time.monotonic()
        last = self._topic_asked.get(chat_id)
        if last is not None and now - last < TOPIC_ASK_INTERVAL_SECONDS:
            return
        self._topic_asked[chat_id] = now
        try:
            await bot.send_message(
                chat_id,
                t.TOPIC_ASK,
                message_thread_id=topics.send_thread(thread),
                reply_markup=keyboards.topic_here(t),
            )
        except TelegramAPIError:  # топик закрыт или у бота нет прав писать в него
            log.info("topic ask not sent", extra={"chat_id": chat_id})


def usage_event(event: TelegramObject) -> tuple[str, dict[str, str]] | None:
    """Команда или кнопка → событие аналитики. Только имя команды и префикс/действие кнопки:
    ни аргументов команды, ни значений из callback_data (id, коды) — specs/v2.md, В16.
    """
    if isinstance(event, Message) and event.text:
        match = COMMAND_RE.match(event.text.lower())
        return ("command", {"command": match.group(1)}) if match else None
    if isinstance(event, CallbackQuery) and event.data:
        prefix, _, rest = event.data.partition(":")
        props = {"prefix": prefix[:16]}
        action = rest.split(":", 1)[0]
        if CALLBACK_PART_RE.fullmatch(action):
            props["action"] = action
        return "button", props
    return None


class EventsMiddleware(BaseMiddleware):
    """Пишет в events команды и нажатия кнопок (specs/v2.md, В16).

    Inner-middleware: срабатывает только для апдейтов, которые нашли хендлер, и в той же
    транзакции — если хендлер упал, события нет.
    """

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        result = await handler(event, data)
        usage = usage_event(event)
        if usage is not None:
            user: User | None = data.get("user")
            space: Space | None = data.get("space")
            name, props = usage
            await events.track(
                data["session"], name,
                user_id=user.id if user else None, space_id=space.id if space else None,
                **props,
            )  # fmt: skip
        return result
