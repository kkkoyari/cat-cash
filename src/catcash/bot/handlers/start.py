"""/start и онбординг личного спейса: «Всё верно?» → просьба о первой трате (SPEC 8.2, v2 В2)."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import CommandStart, Filter
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import keyboards, menu, sending
from catcash.bot.callback_data import OnboardingCb
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.bot.middlewares import defaults_from
from catcash.config import Settings
from catcash.db.models import Space, User
from catcash.i18n import Texts
from catcash.repositories import pending_inputs
from catcash.services import currency, events, spaces, timeutil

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
    await message.answer(confirm_text(space, t), reply_markup=keyboards.onboarding_confirm(t))


def confirm_text(space: Space, t: Texts) -> str:
    """Экран «Всё верно?»: угаданные валюта и пояс (specs/v2.md, В2; группа — В22)."""
    offset = timeutil.utc_offset_label(space.timezone)
    if space.type == "family":
        return t.group_confirm(space.base_currency, space.timezone, offset)
    return t.onboarding_confirm(space.base_currency, space.timezone, offset)


def _is_group(query: CallbackQuery) -> bool:
    return isinstance(query.message, Message) and query.message.chat.type != "private"


async def _show_confirm(query: CallbackQuery, space: Space, t: Texts) -> None:
    """Вернуться к экрану «Всё верно?» в том же сообщении."""
    if isinstance(query.message, Message):
        await query.message.edit_text(
            confirm_text(space, t), reply_markup=keyboards.onboarding_confirm(t)
        )


async def on_confirm(
    query: CallbackQuery,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    """«Всё верно»: онбординг закончен, просим записать первую трату."""
    await query.answer()
    if space is None:
        return
    if isinstance(query.message, Message):
        offset = timeutil.utc_offset_label(space.timezone)
        await query.message.edit_text(
            t.onboarding_summary(space.base_currency, space.timezone, offset)
        )
    await events.track(session, "onboarding_done", user_id=user.id, space_id=space.id)
    if space.type == "family":  # группа (specs/v2 В22): просьба о первой трате — в чат группы
        assert isinstance(query.message, Message)
        await sending.send(bot, space, query.message.chat.id, t.GROUP_DONE)
        return
    markup = await menu.remove_keyboard(session, user)  # и кнопку геопозиции, если была
    await bot.send_message(query.from_user.id, t.ONBOARDING_DONE, reply_markup=markup)


async def cmd_start(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    settings: Settings,
    t: Texts,
) -> None:
    if space is not None:
        await message.answer(t.START_AGAIN, reply_markup=await menu.remove_keyboard(session, user))
        return
    await _start_onboarding(message, session, user, settings, t)


async def on_currency_menu(query: CallbackQuery, t: Texts) -> None:
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(t.ASK_CURRENCY, reply_markup=keyboards.onboarding_currency(t))


async def on_currency(
    query: CallbackQuery,
    callback_data: OnboardingCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    t: Texts,
) -> None:
    if space is None or not CURRENCY_RE.match(callback_data.value):
        await query.answer()
        return
    if not await spaces.set_onboarding_currency(session, space, callback_data.value.upper()):
        await query.answer(t.CURRENCY_LOCKED, show_alert=True)
        return
    await query.answer()
    await events.track(
        session, "onboarding_currency", user_id=user.id,
        space_id=space.id, currency=space.base_currency, custom=False,
    )  # fmt: skip
    await _show_confirm(query, space, t)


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
    if _is_group(query):  # в группе — ответом на вопрос, чтобы не перехватить траты (В22)
        assert isinstance(query.message, Message)
        chat_id = query.message.chat.id
        prompt = await sending.send(
            bot, space, chat_id, t.ASK_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT")
        )
        payload = {"flow": "onboarding", "prompt_message_id": prompt.message_id}
    else:
        chat_id = query.from_user.id
        await bot.send_message(
            chat_id, t.ASK_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT")
        )
        payload = {"flow": "onboarding"}
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=chat_id,
        space_id=space.id,
        kind=PENDING_CURRENCY,
        payload=payload,
        expires_at=datetime.now(UTC) + PENDING_TTL,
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
    await events.track(
        session, "onboarding_currency", user_id=user.id, space_id=space.id,
        currency=space.base_currency, custom=True,
    )  # fmt: skip
    await message.answer(confirm_text(space, t), reply_markup=keyboards.onboarding_confirm(t))


async def on_timezone_list(query: CallbackQuery, bot: Bot, t: Texts) -> None:
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(t.CHOOSE_TIMEZONE, reply_markup=keyboards.timezone_list())
    if _is_group(query):  # геопозицию Telegram даёт запросить только в личке
        return
    await bot.send_message(
        query.from_user.id, t.SEND_LOCATION_HINT, reply_markup=keyboards.request_location(t)
    )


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
    if space.type == "family":
        await spaces.set_space_timezone(session, space, user, tz, datetime.now(UTC))
    else:
        await spaces.set_timezone(session, user, space, tz, datetime.now(UTC))
    await query.answer()
    await events.track(
        session, "onboarding_timezone", user_id=user.id, space_id=space.id, via="button"
    )
    await _show_confirm(query, space, t)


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
    await events.track(
        session, "onboarding_timezone", user_id=user.id, space_id=space.id, via="location"
    )
    await message.answer(confirm_text(space, t), reply_markup=keyboards.onboarding_confirm(t))


async def onboarding_fallback(
    message: Message, session: AsyncSession, user: User, settings: Settings, t: Texts
) -> None:
    """Личка без личного спейса: любое сообщение запускает онбординг, а не запись."""
    await _start_onboarding(message, session, user, settings, t)


def create_router() -> Router:
    router = Router(name="start")
    private = F.chat.type == "private"
    # кнопки «Всё верно?» — и в личке, и в группе (specs/v2 В22); сообщения — только в личке,
    # кроме ответа на вопрос о своей валюте в группе
    router.message.register(cmd_start, private, CommandStart())
    router.callback_query.register(on_confirm, OnboardingCb.filter(F.action == "ok"))
    router.callback_query.register(on_currency_menu, OnboardingCb.filter(F.action == "cur_menu"))
    router.callback_query.register(on_currency, OnboardingCb.filter(F.action == "cur"))
    router.callback_query.register(on_currency_other, OnboardingCb.filter(F.action == "cur_other"))
    router.message.register(
        on_currency_code,
        private,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(PENDING_CURRENCY),
    )
    router.message.register(
        on_currency_code,
        F.chat.type != "private",
        F.text,
        PendingInputFilter(PENDING_CURRENCY, reply_to_prompt=True),
    )
    router.callback_query.register(on_timezone_list, OnboardingCb.filter(F.action == "tz_list"))
    router.callback_query.register(on_timezone, OnboardingCb.filter(F.action == "tz"))
    router.message.register(on_location, private, F.location)
    router.message.register(onboarding_fallback, private, NoSpace(), ~F.text.startswith("/"))
    return router
