"""Бот в группе: добавление, удаление, миграция в супергруппу, выход участников (SPEC 8.2)."""

import logging
from datetime import UTC, datetime

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.types import ChatMemberUpdated, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot import keyboards, sending
from catcash.bot.handlers.start import confirm_text
from catcash.bot.middlewares import defaults_from, to_telegram_user
from catcash.config import Settings
from catcash.services import context, events, spaces

log = logging.getLogger(__name__)

GROUP_TYPES = {"group", "supergroup"}
PRESENT = {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}
GONE = {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}


def _is_present(member: object) -> bool:
    status = getattr(member, "status", None)
    if status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(member, "is_member", False))
    return status in PRESENT


async def on_bot_membership(
    event: ChatMemberUpdated, session: AsyncSession, bot: Bot, settings: Settings
) -> None:
    was_present = _is_present(event.old_chat_member)
    is_present = _is_present(event.new_chat_member)
    if is_present and not was_present:
        defaults = defaults_from(settings)
        adder = await context.upsert_user(session, to_telegram_user(event.from_user), defaults)
        space, changed = await spaces.attach_family_space(
            session,
            telegram_chat_id=event.chat.id,
            title=event.chat.title or i18n.get(adder.language).FAMILY_SPACE_NAME,
            owner=adder,
            defaults=defaults,
            now=datetime.now(UTC),
        )
        log.info("bot added to group", extra={"space_id": space.id, "changed": changed})
        if changed:
            # как в личке (specs/v2 В22): угаданные валюта, пояс и язык — «Всё верно?» кнопками
            t = i18n.get(space.language)
            await sending.send(
                bot, space, event.chat.id, confirm_text(space, t),
                reply_markup=keyboards.onboarding_confirm(t),
            )  # fmt: skip
            await events.track(session, "onboarding_shown", user_id=adder.id, space_id=space.id)
            if event.chat.is_forum and space.topic_id is None:
                # группа с топиками: где вести учёт (SPEC 14.2); сообщение — в General
                await bot.send_message(
                    event.chat.id, t.TOPIC_ASK, reply_markup=keyboards.topic_here(t)
                )
    elif was_present and not is_present:
        await spaces.archive_family_space(session, event.chat.id)
        log.info("bot removed from group", extra={"chat_id": event.chat.id})


async def on_member_change(event: ChatMemberUpdated, session: AsyncSession) -> None:
    if event.new_chat_member.status in GONE and not event.new_chat_member.user.is_bot:
        await spaces.member_left(
            session, event.chat.id, event.new_chat_member.user.id, datetime.now(UTC)
        )


async def on_migrate_to(message: Message, session: AsyncSession) -> None:
    assert message.migrate_to_chat_id is not None
    if await spaces.migrate_chat(session, message.chat.id, message.migrate_to_chat_id):
        log.info("space migrated to supergroup", extra={"chat_id": message.migrate_to_chat_id})


async def on_migrate_from(message: Message, session: AsyncSession) -> None:
    assert message.migrate_from_chat_id is not None
    if await spaces.migrate_chat(session, message.migrate_from_chat_id, message.chat.id):
        log.info("space migrated to supergroup", extra={"chat_id": message.chat.id})


def create_router() -> Router:
    router = Router(name="membership")
    router.my_chat_member.register(on_bot_membership, F.chat.type.in_(GROUP_TYPES))
    router.chat_member.register(on_member_change, F.chat.type.in_(GROUP_TYPES))
    router.message.register(on_migrate_to, F.migrate_to_chat_id)
    router.message.register(on_migrate_from, F.migrate_from_chat_id)
    return router
