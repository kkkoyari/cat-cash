from datetime import UTC, date, datetime

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import cards, formatting, keyboards, menu, replies
from catcash.bot.callback_data import FamilyCb
from catcash.bot.filters import CURRENCY_RE
from catcash.db.models import BudgetAllocation, Space, Transaction, User
from catcash.i18n import Texts
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import currency, records, reports, timeutil

LAST_LIMIT = 10


async def cmd_help(message: Message, session: AsyncSession, user: User, t: Texts) -> None:
    await message.answer(t.HELP, reply_markup=await menu.remove_keyboard(session, user))


async def cmd_currency(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    user: User,
    space: Space | None,
    t: Texts,
) -> None:
    """/currency CODE · /currency off — валюта ввода участника в этом спейсе (SPEC 8.9)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    arg = (command.args or "").strip()
    if not arg:
        member = await spaces_repo.get_active_member(session, space.id, user.id)
        current = member.input_currency.strip() if member and member.input_currency else None
        await message.answer(t.input_currency_status(current, space.base_currency))
        return
    if arg.lower() in ("off", "выкл"):
        await spaces_repo.set_input_currency(session, space.id, user.id, None)
        await message.answer(t.input_currency_off(space.base_currency))
        return
    if not CURRENCY_RE.match(arg):
        await message.answer(t.CURRENCY_USAGE)
        return
    code = arg.upper()
    if code == space.base_currency:
        await spaces_repo.set_input_currency(session, space.id, user.id, None)
        await message.answer(t.input_currency_off(space.base_currency))
        return
    if code not in await currency.supported_currencies(session):
        await message.answer(t.unknown_currency(code))
        return
    await spaces_repo.set_input_currency(session, space.id, user.id, code)
    await message.answer(t.input_currency_set(code))


async def cmd_budget(
    message: Message, session: AsyncSession, user: User, space: Space | None, bot: Bot, t: Texts
) -> None:
    """Бюджет текущего периода (SPEC 8.9)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    text, markup = await replies.budget_text(session, space, t), keyboards.budget_actions(t)
    suggestion = await replies.suggestion_text(session, space, t, user.id)
    if suggestion is not None:  # шаблона нет, а трат достаточно (specs/v2 В12)
        text += "\n\n" + suggestion
        markup = keyboards.budget_suggestion(t, reconcile=True)
    await message.answer(text, reply_markup=markup, parse_mode=formatting.HTML)
    await menu.hide_stale_keyboard(message, bot, session, user, t)


def _today(space: Space) -> date:
    return timeutil.local_date(datetime.now(UTC), space.timezone)


async def show_report(
    message: Message, session: AsyncSession, space: Space | None, t: Texts, args: str = ""
) -> None:
    """Доходы, расходы по категориям, участники (семья), итог периода (SPEC 8.9)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    period = reports.parse_period(args, space, _today(space))
    if period is None:
        await message.answer(t.PERIOD_HELP)
        return
    rep = await reports.build_report(session, space, period)
    text = formatting.report(
        rep, t, base_currency=space.base_currency, today=_today(space),
        funds=await records.fund_balances(session, space),
    )  # fmt: skip
    await message.answer(text, parse_mode=formatting.HTML)


async def cmd_debts(message: Message, session: AsyncSession, space: Space | None, t: Texts) -> None:
    """Кто кому должен (specs/v2 В6)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    await message.answer(await replies.debts_text(session, space, t), parse_mode=formatting.HTML)


async def cmd_report(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    await show_report(message, session, space, t, command.args or "")
    if space is not None:
        await menu.hide_stale_keyboard(message, bot, session, user, t)


async def cmd_last(message: Message, session: AsyncSession, space: Space | None, t: Texts) -> None:
    """Последние 10 записей — каждая своей карточкой с кнопками (SPEC 8.9)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    txs = await transactions_repo.latest(session, space.id, LAST_LIMIT)
    allocations = await budgets_repo.latest_allocations(session, space.id, LAST_LIMIT)
    items: list[Transaction | BudgetAllocation] = sorted(
        [*txs, *allocations], key=lambda r: (r.created_at, r.id), reverse=True
    )[:LAST_LIMIT]
    if not items:
        await message.answer(t.NO_RECORDS)
        return
    for record in reversed(items):  # новые — внизу, как в чате
        if isinstance(record, BudgetAllocation):
            text = await cards.render_allocation_card(session, space, record)
            markup = keyboards.allocation_card(record.id, t)
        else:
            text = await cards.render_card(session, space, record)
            markup = keyboards.card_for(record, t)
        await message.answer(text, reply_markup=markup, parse_mode=formatting.HTML)


async def _send_family(message: Message, session: AsyncSession, family: Space, t: Texts) -> None:
    """Семейный бюджет в личке — на языке пользователя; категории — как названы в семье."""
    today = _today(family)
    period = reports.budget_month(family, today)
    rep = await reports.build_report(session, family, period)
    await message.answer(
        f"👨‍👩‍👧 {formatting.bold(formatting.esc(family.name))}\n\n"
        + await replies.budget_text(session, family, t)
        + "\n\n"
        + formatting.report(rep, t, base_currency=family.base_currency, today=today),
        parse_mode=formatting.HTML,
    )


async def cmd_family(message: Message, session: AsyncSession, user: User, t: Texts) -> None:
    """Только личка: семейный бюджет, только чтение (SPEC 8.9, 8.11)."""
    if message.chat.type != "private":
        await message.answer(t.PRIVATE_ONLY)
        return
    families = await spaces_repo.list_families_of(session, user.id)
    if not families:
        await message.answer(t.NO_FAMILIES)
    elif len(families) == 1:
        await _send_family(message, session, families[0], t)
    else:
        await message.answer(t.CHOOSE_FAMILY, reply_markup=keyboards.families(families))


async def on_family(
    query: CallbackQuery, callback_data: FamilyCb, session: AsyncSession, user: User, t: Texts
) -> None:
    await query.answer()
    family = next(
        (
            s
            for s in await spaces_repo.list_families_of(session, user.id)
            if s.id == callback_data.space_id
        ),
        None,
    )
    if family is None or not isinstance(query.message, Message):
        return
    await _send_family(query.message, session, family, t)


async def cmd_export(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    space: Space | None,
    t: Texts,
) -> None:
    """CSV за период (SPEC 8.9)."""
    if space is None:
        await message.answer(t.NEED_START)
        return
    period = reports.parse_period(command.args or "", space, _today(space))
    if period is None:
        await message.answer(t.PERIOD_HELP.replace("/report", "/export"))
        return
    data = await reports.export_csv(session, space, period)
    name = f"catcash-{period.first_day:%Y%m%d}-{period.last_day:%Y%m%d}.csv"
    await message.answer_document(BufferedInputFile(data, filename=name))


def create_router() -> Router:
    router = Router(name="commands")
    router.message.register(cmd_report, Command("report"))
    router.message.register(cmd_last, Command("last"))
    router.message.register(cmd_family, Command("family"))
    router.callback_query.register(on_family, FamilyCb.filter())
    router.message.register(cmd_export, Command("export"))
    router.message.register(cmd_budget, Command("budget"))
    router.message.register(cmd_debts, Command("debts"))
    router.message.register(cmd_help, Command("help"))
    router.message.register(cmd_currency, Command("currency"))
    return router
