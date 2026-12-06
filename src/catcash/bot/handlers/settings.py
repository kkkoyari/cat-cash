"""/settings: валюта, пояс, день начала месяца, бюджет, категории, алерты, отчёт (SPEC 8.10)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards, sending
from catcash.bot.callback_data import SettingsCb
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.db.models import BudgetPeriod, PendingInput, Space, User
from catcash.i18n import Texts
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import pending_inputs
from catcash.services import budgets, context, currency, spaces

PENDING_SETTINGS_CURRENCY = "settings_currency"
PENDING_BUDGET_TEMPLATE = "budget_template"
PENDING_CATEGORY_ADD = "category_add"
PENDING_CATEGORY_RENAME = "category_rename"
PENDING_ALERTS = "alert_rules"
PENDING_TTL = timedelta(minutes=10)


def _space_name(space: Space, t: Texts) -> str:
    return t.PERSONAL_BUDGET if space.type == "personal" else f"«{space.name}»"


def _range(period: BudgetPeriod | None, space: Space, t: Texts) -> str:
    return formatting.period_range(period, space.timezone, t) if period is not None else "—"


async def _menu_text(session: AsyncSession, space: Space, t: Texts) -> str:
    return t.settings_menu(
        _space_name(space, t),
        space.base_currency,
        space.timezone,
        space.month_start_day,
        await budgets_repo.list_alert_thresholds(session, space.id),
        space.weekly_report_enabled,
        spaces.reminder_label(space),
    )


async def _categories_text(session: AsyncSession, space: Space, t: Texts) -> str:
    categories = await categories_repo.list_all(session, space.id)

    def labels(kind: str) -> list[str]:
        return [
            f"{c.emoji} {c.name}".strip()
            for c in categories
            if c.kind == kind and not c.is_archived
        ]

    return t.categories_list(
        labels("expense"),
        labels("income"),
        # скрытые категории каталога (specs/v2 В9) — не архив пользователя
        sum(c.is_archived and c.default_key not in spaces.CATALOG_KEYS for c in categories),
        labels("savings"),
    )


async def _currency_choice(
    session: AsyncSession, space: Space, code: str, t: Texts
) -> tuple[str, object]:
    """Текст и клавиатура после выбора валюты: подтверждение пересчёта или сразу смена."""
    code = code.upper()
    if code == space.base_currency:
        return t.base_currency_same(code), keyboards.settings_menu(t)
    if not await currency.is_known(session, code):
        return t.unknown_currency(code), keyboards.settings_currency(t)
    count = await currency.count_records(session, space.id)
    if count:
        return t.confirm_recalc(space.base_currency, code, count), keyboards.confirm_recalc(code, t)
    return await _apply(session, space, code, t)


async def _apply(session: AsyncSession, space: Space, code: str, t: Texts) -> tuple[str, object]:
    try:
        async with session.begin_nested():  # при нехватке курса откатываем только пересчёт
            count = await currency.change_base_currency(session, space, code)
    except currency.UnsupportedCurrencyError as exc:
        await session.refresh(space)
        return t.no_rate(exc.currency), keyboards.settings_menu(t)
    return t.base_currency_changed(code, count), keyboards.settings_menu(t)


async def ask(
    bot: Bot,
    session: AsyncSession,
    user: User,
    space: Space,
    chat_id: int,
    kind: str,
    prompt: str,
    placeholder: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Приглашение с ForceReply; ответ на него — и только он — считается вводом (pending_inputs)."""
    sent = await sending.send(
        bot, space, chat_id, prompt, reply_markup=keyboards.force_reply(placeholder)
    )
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=chat_id,
        space_id=space.id,
        kind=kind,
        payload={**(payload or {}), "prompt_message_id": sent.message_id},
        expires_at=datetime.now(UTC) + PENDING_TTL,
    )


async def cmd_settings(
    message: Message, session: AsyncSession, space: Space | None, t: Texts
) -> None:
    if space is None:
        await message.answer(t.NEED_START)
        return
    await message.answer(
        await _menu_text(session, space, t), reply_markup=keyboards.settings_menu(t)
    )


async def show_categories(
    message: Message, session: AsyncSession, space: Space | None, t: Texts
) -> None:
    """Раздел «Категории» без главного меню настроек — кнопка нижнего меню (SPEC 16)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    await message.answer(
        await _categories_text(session, space, t), reply_markup=keyboards.settings_categories(t)
    )


async def on_settings(
    query: CallbackQuery,
    callback_data: SettingsCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    if space is None:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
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
            text, markup = await _menu_text(session, space, t), keyboards.settings_menu(t)
        case "cur":
            text, markup = t.CHOOSE_BASE_CURRENCY, keyboards.settings_currency(t)
        case "set" if CURRENCY_RE.match(callback_data.value):
            text, markup = await _currency_choice(session, space, callback_data.value, t)
        case "confirm" if CURRENCY_RE.match(callback_data.value):
            text, markup = await _apply(session, space, callback_data.value.upper(), t)
        case "other":
            await ask(
                bot, session, user, space, message.chat.id, PENDING_SETTINGS_CURRENCY,
                t.ASK_CURRENCY_CODE, "KZT",
            )  # fmt: skip
            return
        case "budget":
            items = await budgets.template(session, space)
            text, markup = (
                formatting.budget_template(items, space.base_currency, t),
                keyboards.settings_menu(t),
            )
            ask_template = True
        case "tz":
            text, markup = t.CHOOSE_TIMEZONE, keyboards.settings_timezones(t)
        case "tz_set":
            try:
                period = await spaces.set_space_timezone(
                    session, space, user, callback_data.value, datetime.now(UTC)
                )
            except spaces.SettingsInputError as exc:
                await message.answer(t.settings_error(exc.code, exc.value))
                return
            text = t.timezone_set(callback_data.value, _range(period, space, t))
            markup = keyboards.settings_menu(t)
        case "msd":
            text, markup = t.CHOOSE_MONTH_DAY, keyboards.settings_month_days(t)
        case "msd_set" if callback_data.value.isdigit():
            try:
                period = await spaces.set_month_start_day(
                    session, space, int(callback_data.value), datetime.now(UTC)
                )
            except spaces.SettingsInputError as exc:
                await message.answer(t.settings_error(exc.code, exc.value))
                return
            text = t.month_day_set(int(callback_data.value), _range(period, space, t))
            markup = keyboards.settings_menu(t)
        case "cats":
            text, markup = (
                await _categories_text(session, space, t),
                keyboards.settings_categories(t),
            )
        case "cat_add" | "cat_add_income" | "cat_add_fund":
            kind = {"cat_add_income": "income", "cat_add_fund": "savings"}.get(
                callback_data.action, "expense"
            )
            await ask(
                bot, session, user, space, message.chat.id, PENDING_CATEGORY_ADD,
                t.ASK_CATEGORY_NAME, t.CATEGORY_PLACEHOLDER, payload={"kind": kind},
            )  # fmt: skip
            return
        case "cat_ren" | "cat_arch":
            categories = await categories_repo.list_active(session, space.id)
            if callback_data.action == "cat_arch":
                categories = [c for c in categories if not c.is_default]
            pick = "cat_ren_pick" if callback_data.action == "cat_ren" else "cat_arch_pick"
            text = t.CHOOSE_CATEGORY
            markup = keyboards.settings_category_pick(categories, pick, t)
        case "cat_ren_pick" if callback_data.value.isdigit():
            await ask(
                bot, session, user, space, message.chat.id, PENDING_CATEGORY_RENAME,
                t.ASK_CATEGORY_RENAME, t.CATEGORY_PLACEHOLDER,
                payload={"category_id": int(callback_data.value)},
            )  # fmt: skip
            return
        case "cat_arch_pick" if callback_data.value.isdigit():
            try:
                category = await spaces.archive_category(session, space, int(callback_data.value))
            except spaces.SettingsInputError as exc:
                await message.answer(t.settings_error(exc.code, exc.value))
                return
            label = f"{category.emoji} {category.name}".strip()
            text = t.category_archived(label) + "\n\n" + await _categories_text(session, space, t)
            markup = keyboards.settings_categories(t)
        case "cat_catalog":  # каталог категорий (specs/v2 В9)
            hidden = await spaces.catalog_hidden(session, space)
            if not hidden:
                text = t.CATALOG_EMPTY + "\n\n" + await _categories_text(session, space, t)
                markup = keyboards.settings_categories(t)
            else:
                text = t.CHOOSE_FROM_CATALOG
                markup = keyboards.settings_category_pick(hidden, "cat_catalog_pick", t)
        case "cat_catalog_pick" if callback_data.value.isdigit():
            try:
                category = await spaces.enable_category(session, space, int(callback_data.value))
            except spaces.SettingsInputError as exc:
                await message.answer(t.settings_error(exc.code, exc.value))
                return
            label = f"{category.emoji} {category.name}".strip()
            text = t.category_enabled(label) + "\n\n" + await _categories_text(session, space, t)
            markup = keyboards.settings_categories(t)
        case "alerts":
            await ask(
                bot, session, user, space, message.chat.id, PENDING_ALERTS,
                t.ASK_ALERTS, "80, 100",
            )  # fmt: skip
            return
        case "weekly":
            enabled = await spaces.toggle_weekly_report(session, space)
            text = t.weekly_set(enabled) + "\n\n" + await _menu_text(session, space, t)
            markup = keyboards.settings_menu(t)
        case "remind":
            text, markup = t.CHOOSE_REMINDER, keyboards.settings_reminder(t)
        case "remind_set":
            try:
                await spaces.set_reminder(session, space, callback_data.value)
            except spaces.SettingsInputError:
                return
            text = t.reminder_set(spaces.reminder_label(space))
            text += "\n\n" + await _menu_text(session, space, t)
            markup = keyboards.settings_menu(t)
        case "lang":
            text, markup = t.CHOOSE_LANGUAGE, keyboards.language_choice()
        case "close":
            text = t.SETTINGS_CLOSED
        case _:
            return
    try:
        await message.edit_text(text, reply_markup=markup)  # type: ignore[arg-type]
    except TelegramAPIError:
        pass
    if ask_template:  # ForceReply — последним сообщением, чтобы на него было удобно ответить
        await ask(
            bot, session, user, space, message.chat.id, PENDING_BUDGET_TEMPLATE,
            t.TEMPLATE_PROMPT, t.TEMPLATE_PLACEHOLDER,
        )  # fmt: skip


async def on_currency_code(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    code = (message.text or "").strip()
    if space is None or pending.space_id != space.id:
        return
    if not CURRENCY_RE.match(code):
        await ask(
            bot, session, user, space, message.chat.id, PENDING_SETTINGS_CURRENCY,
            t.BAD_CURRENCY_CODE, "KZT",
        )  # fmt: skip
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    text, markup = await _currency_choice(session, space, code, t)
    await message.answer(text, reply_markup=markup)  # type: ignore[arg-type]


async def on_budget_template(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    """Шаблон бюджета текстом: заменяет budget_defaults и лимиты текущего периода (В3)."""
    if space is None or pending.space_id != space.id:
        return
    categories = await categories_repo.list_active(session, space.id, "expense")
    parsed = budgets.parse_template(message.text or "", categories)
    if parsed.clear:
        await pending_inputs.remove(session, user.id, message.chat.id)
        await budgets.replace_template(session, space, {}, datetime.now(UTC))
        await message.answer(t.TEMPLATE_CLEARED)
        return
    if not parsed.amounts:
        reply = t.template_errors(parsed.errors) if parsed.errors else t.TEMPLATE_NOTHING
        await ask(
            bot, session, user, space, message.chat.id, PENDING_BUDGET_TEMPLATE,
            reply, t.TEMPLATE_PLACEHOLDER,
        )  # fmt: skip
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    await budgets.replace_template(session, space, parsed.amounts, datetime.now(UTC))
    answer = formatting.budget_template(
        await budgets.template(session, space), space.base_currency, t
    )
    if parsed.errors:
        answer += "\n\n" + t.template_errors(parsed.errors)
    await message.answer(answer)


async def on_text_setting(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    """Категории и пороги алертов текстом; ошибка — переспрос новым приглашением."""
    if space is None or pending.space_id != space.id:
        return
    text = (message.text or "").strip()
    try:
        match pending.kind:
            case "category_add":
                kind = pending.payload.get("kind", "expense")
                category = await spaces.add_category(session, space, text, kind)
                answer = t.category_added(f"{category.emoji} {category.name}".strip())
            case "category_rename":
                category = await spaces.rename_category(
                    session, space, int(pending.payload["category_id"]), text
                )
                answer = t.category_renamed(f"{category.emoji} {category.name}".strip())
            case _:
                answer = t.alerts_set(await spaces.set_alert_thresholds(session, space, text))
    except spaces.SettingsInputError as exc:
        placeholder = "80, 100" if pending.kind == PENDING_ALERTS else t.CATEGORY_PLACEHOLDER
        error = t.settings_error(exc.code, exc.value)
        await ask(
            bot, session, user, space, message.chat.id, pending.kind, error, placeholder,
            payload={k: v for k, v in pending.payload.items() if k != "prompt_message_id"},
        )  # fmt: skip
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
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
    router.message.register(
        on_text_setting,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(
            PENDING_CATEGORY_ADD, PENDING_CATEGORY_RENAME, PENDING_ALERTS, reply_to_prompt=True
        ),
    )
    return router
