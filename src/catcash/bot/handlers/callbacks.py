"""Кнопки карточек транзакций (SPEC 8.6)."""

from datetime import UTC, datetime

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards, pipeline, texts
from catcash.bot.callback_data import AllocationCb, TxCb
from catcash.db.models import Space, User
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import context, records


async def on_tx(
    query: CallbackQuery,
    callback_data: TxCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    tx = (
        await transactions_repo.get(session, space.id, callback_data.id)
        if space is not None
        else None
    )
    if space is None or tx is None:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    if tx.deleted_at is not None:
        await query.answer(texts.ALREADY_DELETED)
        return
    message = query.message if isinstance(query.message, Message) else None

    try:
        match callback_data.action:
            case "edit" if tx.type == "INCOME":
                await query.answer(texts.INCOME_EDIT_HINT, show_alert=True)
                return
            case "edit":
                categories = await categories_repo.list_active(session, space.id)
                if message:
                    await message.edit_reply_markup(
                        reply_markup=keyboards.transaction_categories(tx.id, categories)
                    )
            case "cat":
                if await records.set_category(
                    session, space, tx, callback_data.category_id, user.id
                ):
                    await pipeline.refresh_card(bot, session, space, tx)
                    await pipeline.notify_alert(
                        bot, session, space, tx.source_chat_id, callback_data.category_id,
                        tx.spent_at,
                    )  # fmt: skip
            case "cancel":
                if message:
                    await message.edit_reply_markup(reply_markup=keyboards.transaction_card(tx.id))
            case "del":
                await records.soft_delete(session, space, tx, user.id, datetime.now(UTC))
                if message:
                    await message.edit_text(formatting.deleted_card(user.first_name))
    except TelegramAPIError:
        pass  # карточка уже изменена или удалена
    await query.answer()


async def on_allocation(
    query: CallbackQuery,
    callback_data: AllocationCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
) -> None:
    allocation = (
        await budgets_repo.get_allocation(session, space.id, callback_data.id)
        if space is not None
        else None
    )
    if space is None or allocation is None:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(texts.NOT_YOUR_BUDGET, show_alert=True)
        return
    if allocation.deleted_at is not None:
        await query.answer(texts.ALREADY_DELETED)
        return
    if callback_data.action == "del":
        await records.delete_allocation(session, space, allocation, datetime.now(UTC))
        message = query.message if isinstance(query.message, Message) else None
        if message:
            try:
                await message.edit_text(formatting.allocation_deleted(user.first_name))
            except TelegramAPIError:
                pass
        # бюджет категории уменьшился — мог перейти порог (SPEC 8.7)
        await pipeline.notify_alert(
            bot, session, space, allocation.source_chat_id, allocation.category_id,
            datetime.now(UTC),
        )  # fmt: skip
    await query.answer()


def create_router() -> Router:
    router = Router(name="callbacks")
    router.callback_query.register(on_tx, TxCb.filter())
    router.callback_query.register(on_allocation, AllocationCb.filter())
    return router
