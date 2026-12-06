"""Бюджет по фактическим тратам (specs/v2.md В12): кнопки под предложением в /budget и в
итоге месяца."""

from datetime import UTC, datetime

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting
from catcash.bot.callback_data import BudgetSuggestCb
from catcash.bot.handlers import settings as settings_handlers
from catcash.db.models import Space, User
from catcash.i18n import Texts
from catcash.services import budget_suggest, context


async def on_budget_suggest(
    query: CallbackQuery,
    callback_data: BudgetSuggestCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    message = query.message if isinstance(query.message, Message) else None
    if space is None or message is None:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    now = datetime.now(UTC)
    try:
        match callback_data.action:
            case "save":
                items = await budget_suggest.save(session, space, now)
                if not items:
                    await query.answer(t.BUDGET_SUGGEST_GONE, show_alert=True)
                    await message.edit_reply_markup(reply_markup=None)
                    return
                await query.answer()
                await message.edit_text(formatting.budget_template(items, space.base_currency, t))
            case "edit":
                items = await budget_suggest.suggestion(session, space, now)
                if not items:
                    await query.answer(t.BUDGET_SUGGEST_GONE, show_alert=True)
                    return
                await query.answer()
                await settings_handlers.ask(
                    bot, session, user, space, message.chat.id,
                    settings_handlers.PENDING_BUDGET_TEMPLATE,
                    t.TEMPLATE_EDIT_PROMPT + "\n" + formatting.template_lines(items),
                    t.TEMPLATE_PLACEHOLDER,
                )  # fmt: skip
            case "no":
                await budget_suggest.decline(session, space, now)
                await query.answer(t.BUDGET_SUGGEST_LATER, show_alert=True)
                await message.edit_reply_markup(reply_markup=None)
            case _:
                await query.answer()
    except TelegramAPIError:
        pass  # сообщение уже изменено или удалено


def create_router() -> Router:
    router = Router(name="budget_suggest")
    router.callback_query.register(on_budget_suggest, BudgetSuggestCb.filter())
    return router
