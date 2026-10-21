"""/settings: пока только базовая валюта с пересчётом записей (SPEC 8.10, этап 3)."""

from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import keyboards, texts
from catcash.bot.callback_data import SettingsCb
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.db.models import PendingInput, Space, User
from catcash.repositories import pending_inputs
from catcash.services import context, currency

PENDING_SETTINGS_CURRENCY = "settings_currency"
PENDING_TTL = timedelta(minutes=10)


def _space_name(space: Space) -> str:
    return "личный бюджет" if space.type == "personal" else f"«{space.name}»"


def _menu_text(space: Space) -> str:
    return texts.settings_menu(
        _space_name(space), space.base_currency, space.timezone, space.month_start_day
    )


async def _currency_choice(session: AsyncSession, space: Space, code: str) -> tuple[str, object]:
    """Текст и клавиатура после выбора валюты: подтверждение пересчёта или сразу смена."""
    code = code.upper()
    if code == space.base_currency:
        return texts.base_currency_same(code), keyboards.settings_menu()
    if not await currency.is_known(session, code):
        return texts.unknown_currency(code), keyboards.settings_currency()
    count = await currency.count_records(session, space.id)
    if count:
        return texts.confirm_recalc(space.base_currency, code, count), keyboards.confirm_recalc(
            code
        )
    return await _apply(session, space, code)


async def _apply(session: AsyncSession, space: Space, code: str) -> tuple[str, object]:
    try:
        async with session.begin_nested():  # при нехватке курса откатываем только пересчёт
            count = await currency.change_base_currency(session, space, code)
    except currency.UnsupportedCurrencyError as exc:
        await session.refresh(space)
        return texts.no_rate(exc.currency), keyboards.settings_menu()
    return texts.base_currency_changed(code, count), keyboards.settings_menu()


async def cmd_settings(message: Message, space: Space | None) -> None:
    if space is None:
        await message.answer(texts.NEED_START)
        return
    await message.answer(_menu_text(space), reply_markup=keyboards.settings_menu())


async def on_settings(
    query: CallbackQuery,
    callback_data: SettingsCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    if space is None:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    message = query.message if isinstance(query.message, Message) else None
    await query.answer()
    if message is None:
        return

    text: str
    markup: object = None
    match callback_data.action:
        case "menu":
            text, markup = _menu_text(space), keyboards.settings_menu()
        case "cur":
            text, markup = texts.CHOOSE_BASE_CURRENCY, keyboards.settings_currency()
        case "set" if CURRENCY_RE.match(callback_data.value):
            text, markup = await _currency_choice(session, space, callback_data.value)
        case "confirm" if CURRENCY_RE.match(callback_data.value):
            text, markup = await _apply(session, space, callback_data.value.upper())
        case "other":
            await pending_inputs.put(
                session,
                user_id=user.id,
                chat_id=message.chat.id,
                space_id=space.id,
                kind=PENDING_SETTINGS_CURRENCY,
                expires_at=datetime.now(UTC) + PENDING_TTL,
            )
            await bot.send_message(
                message.chat.id, texts.ASK_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT")
            )
            return
        case "close":
            text = texts.SETTINGS_CLOSED
        case _:
            return
    try:
        await message.edit_text(text, reply_markup=markup)  # type: ignore[arg-type]
    except TelegramAPIError:
        pass


async def on_currency_code(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
) -> None:
    code = (message.text or "").strip()
    if space is None or pending.space_id != space.id:
        return
    if not CURRENCY_RE.match(code):
        await message.answer(texts.BAD_CURRENCY_CODE, reply_markup=keyboards.force_reply("KZT"))
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    text, markup = await _currency_choice(session, space, code)
    await message.answer(text, reply_markup=markup)  # type: ignore[arg-type]


def create_router() -> Router:
    router = Router(name="settings")
    router.message.register(cmd_settings, Command("settings"))
    router.callback_query.register(on_settings, SettingsCb.filter())
    router.message.register(
        on_currency_code,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(PENDING_SETTINGS_CURRENCY),
    )
    return router
