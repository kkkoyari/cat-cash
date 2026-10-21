"""/settings: базовая валюта с пересчётом записей и шаблон бюджета (SPEC 8.10)."""

from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards, texts
from catcash.bot.callback_data import SettingsCb
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.db.models import PendingInput, Space, User
from catcash.repositories import categories as categories_repo
from catcash.repositories import pending_inputs
from catcash.services import budgets, context, currency

PENDING_SETTINGS_CURRENCY = "settings_currency"
PENDING_BUDGET_TEMPLATE = "budget_template"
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


async def _ask(
    bot: Bot,
    session: AsyncSession,
    user: User,
    space: Space,
    chat_id: int,
    kind: str,
    prompt: str,
    placeholder: str,
) -> None:
    """Приглашение с ForceReply; ответ на него — и только он — считается вводом (pending_inputs)."""
    sent = await bot.send_message(chat_id, prompt, reply_markup=keyboards.force_reply(placeholder))
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=chat_id,
        space_id=space.id,
        kind=kind,
        payload={"prompt_message_id": sent.message_id},
        expires_at=datetime.now(UTC) + PENDING_TTL,
    )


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
    ask_template = False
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
            await _ask(
                bot, session, user, space, message.chat.id, PENDING_SETTINGS_CURRENCY,
                texts.ASK_CURRENCY_CODE, "KZT",
            )  # fmt: skip
            return
        case "budget":
            items = await budgets.template(session, space)
            text, markup = (
                formatting.budget_template(items, space.base_currency),
                keyboards.settings_menu(),
            )
            ask_template = True
        case "close":
            text = texts.SETTINGS_CLOSED
        case _:
            return
    try:
        await message.edit_text(text, reply_markup=markup)  # type: ignore[arg-type]
    except TelegramAPIError:
        pass
    if ask_template:  # ForceReply — последним сообщением, чтобы на него было удобно ответить
        await _ask(
            bot, session, user, space, message.chat.id, PENDING_BUDGET_TEMPLATE,
            texts.TEMPLATE_PROMPT, "Продукты 40000",
        )  # fmt: skip


async def on_currency_code(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    code = (message.text or "").strip()
    if space is None or pending.space_id != space.id:
        return
    if not CURRENCY_RE.match(code):
        await _ask(
            bot, session, user, space, message.chat.id, PENDING_SETTINGS_CURRENCY,
            texts.BAD_CURRENCY_CODE, "KZT",
        )  # fmt: skip
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    text, markup = await _currency_choice(session, space, code)
    await message.answer(text, reply_markup=markup)  # type: ignore[arg-type]


async def on_budget_template(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    """Шаблон бюджета текстом: заменяет budget_defaults, действует со следующего периода."""
    if space is None or pending.space_id != space.id:
        return
    categories = await categories_repo.list_active(session, space.id)
    parsed = budgets.parse_template(message.text or "", categories)
    if parsed.clear:
        await pending_inputs.remove(session, user.id, message.chat.id)
        await budgets.replace_template(session, space, {})
        await message.answer(texts.TEMPLATE_CLEARED)
        return
    if not parsed.amounts:
        reply = texts.template_errors(parsed.errors) if parsed.errors else texts.TEMPLATE_NOTHING
        await _ask(
            bot, session, user, space, message.chat.id, PENDING_BUDGET_TEMPLATE,
            reply, "Продукты 40000",
        )  # fmt: skip
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    await budgets.replace_template(session, space, parsed.amounts)
    answer = formatting.budget_template(await budgets.template(session, space), space.base_currency)
    if parsed.errors:
        answer += "\n\n" + texts.template_errors(parsed.errors)
    await message.answer(answer)


def create_router() -> Router:
    router = Router(name="settings")
    router.message.register(cmd_settings, Command("settings"))
    router.callback_query.register(on_settings, SettingsCb.filter())
    router.message.register(
        on_currency_code,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(PENDING_SETTINGS_CURRENCY, reply_to_prompt=True),
    )
    router.message.register(
        on_budget_template,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(PENDING_BUDGET_TEMPLATE, reply_to_prompt=True),
    )
    return router
