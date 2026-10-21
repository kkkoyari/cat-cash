"""/start и онбординг личного спейса: валюта → часовой пояс → подсказка (SPEC 8.2)."""

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import CommandStart, Filter
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import keyboards, texts
from catcash.bot.callback_data import OnboardingCb
from catcash.bot.middlewares import defaults_from
from catcash.config import Settings
from catcash.db.models import Space, User
from catcash.repositories import pending_inputs
from catcash.services import spaces, timeutil

log = logging.getLogger(__name__)

PENDING_TTL = timedelta(minutes=10)
PENDING_CURRENCY = "currency_custom"
CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


class NoSpace(Filter):
    async def __call__(self, event: Any, space: Space | None = None) -> bool:
        return space is None


class PendingInputFilter(Filter):
    def __init__(self, *kinds: str) -> None:
        self.kinds = kinds

    async def __call__(
        self, message: Message, session: AsyncSession, user: User
    ) -> bool | dict[str, Any]:
        pending = await pending_inputs.get_active(
            session, user.id, message.chat.id, datetime.now(UTC)
        )
        if pending is None or pending.kind not in self.kinds:
            return False
        return {"pending": pending}


async def _start_onboarding(
    message: Message, session: AsyncSession, user: User, settings: Settings
) -> None:
    space, created = await spaces.ensure_personal_space(
        session, user, defaults_from(settings), datetime.now(UTC)
    )
    if created:
        log.info("personal space created", extra={"space_id": space.id, "user_id": user.id})
    await message.answer(texts.ASK_CURRENCY, reply_markup=keyboards.onboarding_currency())


async def _ask_timezone(bot: Bot, chat_id: int, tz: str) -> None:
    await bot.send_message(
        chat_id,
        texts.ask_timezone(tz, timeutil.utc_offset_label(tz)),
        reply_markup=keyboards.onboarding_timezone(tz),
    )
    await bot.send_message(
        chat_id, texts.SEND_LOCATION_HINT, reply_markup=keyboards.request_location()
    )


async def _finish(bot: Bot, chat_id: int) -> None:
    await bot.send_message(chat_id, texts.ONBOARDING_DONE, reply_markup=ReplyKeyboardRemove())


async def cmd_start(
    message: Message, session: AsyncSession, user: User, space: Space | None, settings: Settings
) -> None:
    if space is not None:
        await message.answer(texts.START_AGAIN)
        return
    await _start_onboarding(message, session, user, settings)


async def on_currency(
    query: CallbackQuery,
    callback_data: OnboardingCb,
    session: AsyncSession,
    space: Space | None,
    bot: Bot,
) -> None:
    if space is None or not CURRENCY_RE.match(callback_data.value):
        await query.answer()
        return
    if not await spaces.set_onboarding_currency(session, space, callback_data.value.upper()):
        await query.answer(texts.CURRENCY_LOCKED, show_alert=True)
        return
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(texts.currency_chosen(space.base_currency))
    await _ask_timezone(bot, query.from_user.id, space.timezone)


async def on_currency_other(
    query: CallbackQuery, session: AsyncSession, user: User, space: Space | None, bot: Bot
) -> None:
    await query.answer()
    if space is None:
        return
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=query.from_user.id,
        space_id=space.id,
        kind=PENDING_CURRENCY,
        payload={"flow": "onboarding"},
        expires_at=datetime.now(UTC) + PENDING_TTL,
    )
    await bot.send_message(
        query.from_user.id, texts.ASK_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT")
    )


async def on_currency_code(
    message: Message, session: AsyncSession, user: User, space: Space | None, bot: Bot
) -> None:
    code = (message.text or "").strip()
    if space is None or not CURRENCY_RE.match(code):
        await message.answer(texts.BAD_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT"))
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    if not await spaces.set_onboarding_currency(session, space, code.upper()):
        await message.answer(texts.CURRENCY_LOCKED)
        return
    await message.answer(texts.currency_chosen(space.base_currency))
    await _ask_timezone(bot, message.chat.id, space.timezone)


async def on_timezone_list(query: CallbackQuery) -> None:
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(texts.CHOOSE_TIMEZONE, reply_markup=keyboards.timezone_list())


async def on_timezone(
    query: CallbackQuery,
    callback_data: OnboardingCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    tz = callback_data.value
    if space is None or not timeutil.is_valid_timezone(tz):
        await query.answer()
        return
    await spaces.set_timezone(session, user, space, tz, datetime.now(UTC))
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(texts.timezone_chosen(tz, timeutil.utc_offset_label(tz)))
    await _finish(bot, query.from_user.id)


async def on_location(
    message: Message, session: AsyncSession, user: User, space: Space | None, bot: Bot
) -> None:
    if space is None or message.location is None:
        return
    tz = timeutil.timezone_by_location(message.location.latitude, message.location.longitude)
    if tz is None:
        await message.answer(texts.LOCATION_UNKNOWN, reply_markup=keyboards.timezone_list())
        return
    await spaces.set_timezone(session, user, space, tz, datetime.now(UTC))
    await message.answer(
        texts.timezone_chosen(tz, timeutil.utc_offset_label(tz)), reply_markup=ReplyKeyboardRemove()
    )
    await _finish(bot, message.chat.id)


async def onboarding_fallback(
    message: Message, session: AsyncSession, user: User, settings: Settings
) -> None:
    """Личка без личного спейса: любое сообщение запускает онбординг, а не запись."""
    await _start_onboarding(message, session, user, settings)


def create_router() -> Router:
    router = Router(name="start")
    router.message.filter(F.chat.type == "private")
    router.callback_query.filter(F.message.chat.type == "private")
    router.message.register(cmd_start, CommandStart())
    router.callback_query.register(on_currency, OnboardingCb.filter(F.action == "cur"))
    router.callback_query.register(on_currency_other, OnboardingCb.filter(F.action == "cur_other"))
    router.message.register(
        on_currency_code, F.text, ~F.text.startswith("/"), PendingInputFilter(PENDING_CURRENCY)
    )
    router.callback_query.register(on_timezone_list, OnboardingCb.filter(F.action == "tz_list"))
    router.callback_query.register(on_timezone, OnboardingCb.filter(F.action == "tz"))
    router.message.register(on_location, F.location)
    router.message.register(onboarding_fallback, NoSpace(), ~F.text.startswith("/"))
    return router
