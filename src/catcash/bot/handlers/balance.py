"""Сверка баланса: /balance, кнопка в /budget и кнопки-ответы (specs/v2.md В19)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import cards, keyboards, reconcile, sending
from catcash.bot.alerts import notify_alert
from catcash.bot.callback_data import BalanceCb
from catcash.bot.filters import PendingInputFilter
from catcash.bot.pipeline.deps import Deps
from catcash.bot.pipeline.parse import run_parse
from catcash.db.models import PendingInput, Space, User
from catcash.i18n import Texts
from catcash.llm import parser
from catcash.repositories import pending_inputs
from catcash.repositories import transactions as transactions_repo
from catcash.services import context
from catcash.services import reconcile as reconcile_service

PENDING_BALANCE = "balance"
PENDING_TTL_MINUTES = 30


async def _ask_amount(
    bot: Bot, session: AsyncSession, user: User, space: Space, chat_id: int, prompt: str, t: Texts
) -> None:
    """ForceReply «Сколько денег у вас сейчас?»; ответ на него — сумма (pending_inputs)."""
    sent = await sending.send(
        bot, space, chat_id, prompt, reply_markup=keyboards.force_reply(t.BALANCE_PLACEHOLDER)
    )
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=chat_id,
        space_id=space.id,
        kind=PENDING_BALANCE,
        payload={"prompt_message_id": sent.message_id},
        expires_at=datetime.now(UTC) + timedelta(minutes=PENDING_TTL_MINUTES),
    )


async def _parts(
    session: AsyncSession, deps: Deps, space: Space, text: str, t: Texts
) -> list[reconcile_service.Part] | None:
    """Суммы из /balance или ответа на «Сколько денег у вас сейчас?».

    Числа с кодами и знаками валют («60000 + 200$ + 200 EGP») — без модели; слова
    («200 баксов, 200 египетских фунтов») — моделью, как ответ на этот вопрос.
    None — суммы не нашлось.
    """
    parts = reconcile_service.parse_parts(text)
    if parts is not None or not text.strip() or len(text) > parser.MAX_TEXT_LENGTH:
        return parts
    result = await run_parse(
        session, deps, space, text, datetime.now(UTC),
        dialog=(parser.Turn("/balance", t.BALANCE_PROMPT),),
    )  # fmt: skip
    if result is None or result[0].kind != "set_balance":
        return None
    return [
        reconcile_service.Part(p.amount, p.currency) for p in result[0].parsed.balance_parts or ()
    ] or None


async def _send_question(
    message: Message,
    session: AsyncSession,
    space: Space,
    parts: list[reconcile_service.Part],
    t: Texts,
) -> None:
    text, markup = await reconcile.question_for_parts(session, space, parts, datetime.now(UTC), t)
    await message.answer(text, reply_markup=markup)


async def cmd_balance(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: Deps,
    t: Texts,
) -> None:
    if space is None:
        await message.answer(t.NEED_START)
        return
    parts = await _parts(session, deps, space, command.args or "", t)
    if parts is None:
        prompt = t.BALANCE_BAD_AMOUNT if command.args else t.BALANCE_PROMPT
        await _ask_amount(bot, session, user, space, message.chat.id, prompt, t)
        return
    await _send_question(message, session, space, parts, t)


async def on_balance_input(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    deps: Deps,
    t: Texts,
) -> None:
    if space is None or pending.space_id != space.id:
        return
    parts = await _parts(session, deps, space, message.text or "", t)
    if parts is None:
        await _ask_amount(bot, session, user, space, message.chat.id, t.BALANCE_BAD_AMOUNT, t)
        return
    await pending_inputs.remove(session, user.id, message.chat.id)
    await _send_question(message, session, space, parts, t)


async def on_balance(
    query: CallbackQuery,
    callback_data: BalanceCb,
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
    await query.answer()
    if callback_data.action == "ask":
        await _ask_amount(bot, session, user, space, message.chat.id, t.BALANCE_PROMPT, t)
        return
    if callback_data.action == "cancel":
        await cards.edit_quietly(bot, message.chat.id, message.message_id, t.RECONCILE_CANCELLED)
        return
    try:
        target = Decimal(callback_data.target)
    except InvalidOperation:
        return
    if await transactions_repo.get_by_bot_message(
        session, space.id, message.chat.id, message.message_id
    ):
        return  # двойное нажатие: вопрос уже стал карточкой записи
    now = datetime.now(UTC)
    try:
        tx = await reconcile_service.record(
            session, space, action=callback_data.action, target=target, author_id=user.id,
            note=t.BALANCE_NOTE, chat_id=message.chat.id, now=now,
        )  # fmt: skip
    except reconcile_service.ReconcileError:
        # пока думали, баланс изменился: показать новую разницу (или «сходится»)
        text, markup = await reconcile.question(session, space, target, t)
        await cards.edit_quietly(bot, message.chat.id, message.message_id, text, markup)
        return
    await transactions_repo.update_fields(
        session, space.id, tx.id, bot_message_id=message.message_id
    )
    tx.bot_message_id = message.message_id
    try:
        await cards.refresh_card(bot, session, space, tx)
    except TelegramAPIError:
        pass
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, message.chat.id, tx.category_id, tx.spent_at)


def create_router() -> Router:
    router = Router(name="balance")
    router.message.register(cmd_balance, Command("balance"))
    router.callback_query.register(on_balance, BalanceCb.filter())
    router.message.register(
        on_balance_input,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(PENDING_BALANCE, reply_to_prompt=True),
    )
    return router
