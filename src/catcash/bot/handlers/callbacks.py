"""Кнопки карточек транзакций (SPEC 8.6) и кнопки-ответы на переспрос (specs/v2 В10)."""

from datetime import UTC, datetime

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import cards, keyboards, pipeline, sending
from catcash.bot.alerts import notify_alert
from catcash.bot.callback_data import AllocationCb, ClarifyCb, TxCb
from catcash.bot.handlers import card_edit
from catcash.db.models import Space, Transaction, User
from catcash.i18n import Texts
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import context, hints, records, spaces


async def on_tx(
    query: CallbackQuery,
    callback_data: TxCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    tx = (
        await transactions_repo.get(session, space.id, callback_data.id)
        if space is not None
        else None
    )
    if space is None or tx is None:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    if tx.deleted_at is not None:
        await query.answer(t.ALREADY_DELETED)
        return
    message = query.message if isinstance(query.message, Message) else None

    try:
        match callback_data.action:
            case "edit":
                if message:
                    await message.edit_reply_markup(reply_markup=keyboards.edit_menu(tx, t))
            case "types":
                if message:
                    await message.edit_reply_markup(reply_markup=keyboards.type_menu(tx, t))
            case "settype":
                await _set_type(query, session, space, user, bot, tx, callback_data.value, t)
                return
            case "cats":
                kind = records.CATEGORY_KINDS.get(tx.type)
                if kind is None:  # у долга категории нет — правка reply-ем
                    await query.answer(t.EDIT_BY_REPLY, show_alert=True)
                    return
                categories = await categories_repo.list_active(session, space.id, kind)
                if message:
                    await message.edit_reply_markup(
                        reply_markup=keyboards.transaction_categories(tx.id, categories, t)
                    )
            case "cat":
                if await records.set_category(
                    session, space, tx, callback_data.category_id, user.id
                ):
                    await hints.remember_record(session, space, tx)
                    await cards.refresh_card(bot, session, space, tx)
                    if tx.type == "EXPENSE":
                        await notify_alert(
                            bot, session, space, tx.source_chat_id, callback_data.category_id,
                            tx.spent_at,
                        )  # fmt: skip
            case "newcat" | "amount" | "curother":
                if message:
                    await card_edit.ask(
                        bot, session, user, space, message, tx, callback_data.action
                    )
            case "curs":
                codes = [space.base_currency, *await records.recent_currencies(session, space)]
                if message:
                    await message.edit_reply_markup(
                        reply_markup=keyboards.currency_menu(tx, codes, t)
                    )
            case "setcur":
                await card_edit.apply_currency(bot, session, space, user, tx, callback_data.value)
            case "enable":  # предложение включить категорию каталога (specs/v2 В9)
                category = await spaces.enable_category(session, space, callback_data.category_id)
                if tx.type == "EXPENSE":
                    await records.set_category(session, space, tx, category.id, user.id)
                    await hints.remember_record(session, space, tx)
                await cards.refresh_card(bot, session, space, tx)
                if tx.type == "EXPENSE":
                    await notify_alert(
                        bot, session, space, tx.source_chat_id, category.id, tx.spent_at
                    )
            case "nosuggest":
                await spaces.decline_suggestion(
                    session, space, callback_data.category_id, datetime.now(UTC)
                )
                await cards.refresh_card(bot, session, space, tx)
            case "cancel":
                if message:
                    await message.edit_reply_markup(reply_markup=keyboards.card_for(tx, t))
            case "del":
                await records.soft_delete(session, space, tx, user.id, datetime.now(UTC))
                if message:
                    await message.edit_text(t.deleted_card(user.first_name))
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
    t: Texts,
) -> None:
    allocation = (
        await budgets_repo.get_allocation(session, space.id, callback_data.id)
        if space is not None
        else None
    )
    if space is None or allocation is None:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    try:
        await context.require_member(session, user.id, space.id)
    except context.NotAMemberError:
        await query.answer(t.NOT_YOUR_BUDGET, show_alert=True)
        return
    if allocation.deleted_at is not None:
        await query.answer(t.ALREADY_DELETED)
        return
    if callback_data.action == "del":
        await records.delete_allocation(session, space, allocation, datetime.now(UTC))
        message = query.message if isinstance(query.message, Message) else None
        if message:
            try:
                await message.edit_text(t.allocation_deleted(user.first_name))
            except TelegramAPIError:
                pass
        # бюджет категории уменьшился — мог перейти порог (SPEC 8.7)
        await notify_alert(
            bot, session, space, allocation.source_chat_id, allocation.category_id,
            datetime.now(UTC),
        )  # fmt: skip
    await query.answer()


async def _set_type(
    query: CallbackQuery,
    session: AsyncSession,
    space: Space,
    user: User,
    bot: Bot,
    tx: Transaction,
    intent: str,
    t: Texts,
) -> None:
    """Смена типа кнопкой (specs/v2 В7): долг спрашивает имя, «в бюджет» делает добавку."""
    message = query.message if isinstance(query.message, Message) else None
    if intent == "debt":
        await query.answer()
        if message:
            await card_edit.ask(bot, session, user, space, message, tx, "debtname")
        return
    catalog = await records.load_catalog(session, space)
    if intent == "allocate":
        allocation = await records.to_allocation(
            session, space, catalog, tx, editor_id=user.id, now=datetime.now(UTC)
        )
        if allocation is None:
            await query.answer(t.CANNOT_TO_BUDGET, show_alert=True)
            return
        await query.answer()
        await budgets_repo.update_allocation(
            session, space.id, allocation.id, bot_message_id=tx.bot_message_id
        )
        allocation.bot_message_id = tx.bot_message_id
        await cards.refresh_allocation_card(bot, session, space, allocation)
        return
    if intent not in records.TX_TYPES:
        await query.answer()
        return
    try:
        await records.change_type(session, space, catalog, tx, intent, editor_id=user.id)
    except records.MissingCategoryError:
        await query.answer(t.NO_FUNDS, show_alert=True)
        return
    await query.answer()
    await hints.remember_record(session, space, tx)
    await cards.refresh_card(bot, session, space, tx)
    # сразу выбор категории нового вида
    kind = records.CATEGORY_KINDS.get(tx.type)
    if message and kind is not None:
        categories = await categories_repo.list_active(session, space.id, kind)
        try:
            await message.edit_reply_markup(
                reply_markup=keyboards.transaction_categories(tx.id, categories, t)
            )
        except TelegramAPIError:
            pass
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, tx.source_chat_id, tx.category_id, tx.spent_at)


async def on_clarify(
    query: CallbackQuery,
    callback_data: ClarifyCb,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: pipeline.Deps,
) -> None:
    """Кнопка-ответ на переспрос = ответ текстом кнопки (specs/v2.md, В10).

    message_id ответа — минус id переспроса: повторное нажатие — повторная доставка, не дубль.
    """
    message = query.message if isinstance(query.message, Message) else None
    await query.answer()
    if space is None or message is None:
        return
    t = sending.texts(space)
    text: str | None = None
    if callback_data.kind == "type":
        text = {
            "expense": t.BTN_ANSWER_EXPENSE,
            "income": t.BTN_ANSWER_INCOME,
            "saving": t.BTN_ANSWER_SAVING,
            "debt": t.BTN_ANSWER_DEBT,
        }.get(callback_data.value)
    elif callback_data.kind == "category" and callback_data.value.isdigit():
        category = await categories_repo.get(session, space.id, int(callback_data.value))
        text = category.name if category else None
    if text is None:
        return
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        pass
    await pipeline.handle_message(
        bot, session, deps, space, user,
        chat_id=message.chat.id, message_id=-message.message_id, text=text,
        sent_at=datetime.now(UTC), reply_to_message_id=message.message_id,
    )  # fmt: skip


def create_router() -> Router:
    router = Router(name="callbacks")
    router.callback_query.register(on_clarify, ClarifyCb.filter())
    router.callback_query.register(on_tx, TxCb.filter())
    router.callback_query.register(on_allocation, AllocationCb.filter())
    return router
