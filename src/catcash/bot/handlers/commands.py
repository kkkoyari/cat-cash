from datetime import UTC, datetime

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, texts
from catcash.bot.filters import CURRENCY_RE
from catcash.db.models import Space, User
from catcash.repositories import spaces as spaces_repo
from catcash.services import budgets, currency


async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP)


async def cmd_currency(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    user: User,
    space: Space | None,
) -> None:
    """/currency CODE · /currency off — валюта ввода участника в этом спейсе (SPEC 8.9)."""
    if space is None:
        await message.answer(texts.NEED_START)
        return
    arg = (command.args or "").strip()
    if not arg:
        member = await spaces_repo.get_active_member(session, space.id, user.id)
        current = member.input_currency.strip() if member and member.input_currency else None
        await message.answer(texts.input_currency_status(current, space.base_currency))
        return
    if arg.lower() in ("off", "выкл"):
        await spaces_repo.set_input_currency(session, space.id, user.id, None)
        await message.answer(texts.input_currency_off(space.base_currency))
        return
    if not CURRENCY_RE.match(arg):
        await message.answer(texts.CURRENCY_USAGE)
        return
    code = arg.upper()
    if code == space.base_currency:
        await spaces_repo.set_input_currency(session, space.id, user.id, None)
        await message.answer(texts.input_currency_off(space.base_currency))
        return
    if code not in await currency.supported_currencies(session):
        await message.answer(texts.unknown_currency(code))
        return
    await spaces_repo.set_input_currency(session, space.id, user.id, code)
    await message.answer(texts.input_currency_set(code))


async def cmd_budget(message: Message, session: AsyncSession, space: Space | None) -> None:
    """Бюджет текущего периода (SPEC 8.9)."""
    if space is None:
        await message.answer(texts.NEED_START)
        return
    period = await budgets.ensure_open_period(session, space, datetime.now(UTC))
    summary = await budgets.period_summary(session, space, period)
    await message.answer(
        formatting.budget_report(
            summary,
            tz=space.timezone,
            base_currency=space.base_currency,
            extra_balance=await budgets.extra_balance(session, space.id),
        )
    )


def create_router() -> Router:
    router = Router(name="commands")
    router.message.register(cmd_budget, Command("budget"))
    router.message.register(cmd_help, Command("help"))
    router.message.register(cmd_currency, Command("currency"))
    return router
