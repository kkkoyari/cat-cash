"""/start и онбординг личного спейса: валюта → часовой пояс → подсказка (SPEC 8.2)."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import CommandStart, Filter
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import keyboards, menu
from catcash.bot.callback_data import OnboardingCb
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.bot.middlewares import defaults_from
from catcash.config import Settings
from catcash.db.models import Space, User
from catcash.i18n import Texts
from catcash.repositories import pending_inputs
from catcash.services import currency, spaces, timeutil

log = logging.getLogger(__name__)

PENDING_TTL = timedelta(minutes=10)
PENDING_CURRENCY = "currency_custom"


class NoSpace(Filter):
    async def __call__(self, event: Any, space: Space | None = None) -> bool:
        return space is None


async def _start_onboarding(
    message: Message, session: AsyncSession, user: User, settings: Settings, t: Texts
) -> None:
    space, created = await spaces.ensure_personal_space(
        session, user, defaults_from(settings), datetime.now(UTC)
    )
    if created:
        log.info("personal space created", extra={"space_id": space.id, "user_id": user.id})
    await message.answer(t.ASK_CURRENCY, reply_markup=keyboards.onboarding_currency(t))


async def _ask_timezone(bot: Bot, chat_id: int, tz: str, t: Texts) -> None:
    await bot.send_message(
        chat_id,
        t.ask_timezone(tz, timeutil.utc_offset_label(tz)),
        reply_markup=keyboards.onboarding_timezone(tz, t),
    )
    await bot.send_message(
        chat_id, t.SEND_LOCATION_HINT, reply_markup=keyboards.request_location(t)
    )


async def _finish(bot: Bot, session: AsyncSession, user: User, chat_id: int, t: Texts) -> None:
    """Конец онбординга: подсказка; убираем кнопку геопозиции."""
    markup = await menu.remove_keyboard(session, user)
    await bot.send_message(chat_id, t.ONBOARDING_DONE, reply_markup=markup)


async def cmd_start(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    settings: Settings,
    bot: Bot,
    t: Texts,
) -> None:
    if space is not None:
        await message.answer(t.START_AGAIN, reply_markup=await menu.remove_keyboard(session, user))
        return
    await _start_onboarding(message, session, user, settings, t)


async def on_currency(
    query: CallbackQuery,
    callback_data: OnboardingCb,
    session: AsyncSession,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    if space is None or not CURRENCY_RE.match(callback_data.value):
        await query.answer()
        return
    if not await spaces.set_onboarding_currency(session, space, callback_data.value.upper()):
        await query.answer(t.CURRENCY_LOCKED, show_alert=True)
        return
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(t.currency_chosen(space.base_currency))
    await _ask_timezone(bot, query.from_user.id, space.timezone, t)


async def on_currency_other(
    query: CallbackQuery,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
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
        query.from_user.id, t.ASK_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT")
    )


async def on_currency_code(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    code = (message.text or "").strip()
    if space is None or not CURRENCY_RE.match(code):
        await message.answer(t.BAD_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT"))
        return
    code = code.upper()
    if not await currency.is_known(session, code):
        await message.answer(t.unknown_currency(code), reply_markup=keyboards.force_reply("KZT"))
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    if not await spaces.set_onboarding_currency(session, space, code):
        await message.answer(t.CURRENCY_LOCKED)
        return
    await message.answer(t.currency_chosen(space.base_currency))
    await _ask_timezone(bot, message.chat.id, space.timezone, t)


async def on_timezone_list(query: CallbackQuery, t: Texts) -> None:
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(t.CHOOSE_TIMEZONE, reply_markup=keyboards.timezone_list())


async def on_timezone(
    query: CallbackQuery,
    callback_data: OnboardingCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    tz = callback_data.value
    if space is None or not timeutil.is_valid_timezone(tz):
        await query.answer()
        return
    await spaces.set_timezone(session, user, space, tz, datetime.now(UTC))
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(t.timezone_chosen(tz, timeutil.utc_offset_label(tz)))
    await _finish(bot, session, user, query.from_user.id, t)


async def on_location(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    if space is None or message.location is None:
        return
    tz = timeutil.timezone_by_location(message.location.latitude, message.location.longitude)
    if tz is None:
        await message.answer(t.LOCATION_UNKNOWN, reply_markup=keyboards.timezone_list())
        return
    await spaces.set_timezone(session, user, space, tz, datetime.now(UTC))
    await message.answer(t.timezone_chosen(tz, timeutil.utc_offset_label(tz)))
    await _finish(bot, session, user, message.chat.id, t)  # меню заменит кнопку геопозиции


async def onboarding_fallback(
    message: Message, session: AsyncSession, user: User, settings: Settings, t: Texts
) -> None:
    """Личка без личного спейса: любое сообщение запускает онбординг, а не запись."""
    await _start_onboarding(message, session, user, settings, t)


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
