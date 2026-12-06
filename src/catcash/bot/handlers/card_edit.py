"""Правка карточки текстом по кнопке (specs/v2.md В7): сумма, валюта, новая категория, имя
должника. Ввод — ответом на приглашение с ForceReply (pending_inputs), как в /settings."""

from datetime import UTC, datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.amounts import expand_sums
from catcash.bot import cards, keyboards, sending
from catcash.bot.alerts import notify_alert
from catcash.bot.filters import CURRENCY_RE, PendingInputFilter
from catcash.db.models import PendingInput, Space, Transaction, User
from catcash.i18n import Texts
from catcash.repositories import pending_inputs
from catcash.repositories import transactions as transactions_repo
from catcash.services import currency, hints, reconcile, records, spaces

PENDING_TTL = timedelta(minutes=10)
# действие кнопки → вид ожидаемого ввода
KINDS = {
    "amount": "tx_amount",
    "curother": "tx_currency",
    "newcat": "tx_new_category",
    "debtname": "tx_debt_name",
}


async def ask(
    bot: Bot,
    session: AsyncSession,
    user: User,
    space: Space,
    message: Message,
    tx: Transaction,
    action: str,
    prompt: str | None = None,
) -> None:
    """ForceReply-приглашение; ответ на него правит запись tx."""
    t = sending.texts(space)
    prompts = {
        "amount": (t.ASK_NEW_AMOUNT, "1100"),
        "curother": (t.ASK_NEW_CURRENCY, "USD"),
        "newcat": (t.ASK_CATEGORY_NAME, t.CATEGORY_PLACEHOLDER),
        "debtname": (t.DEBT_WHO, t.DEBT_NAME_PLACEHOLDER),
    }
    text, placeholder = prompts[action]
    sent = await sending.send(
        bot, space, message.chat.id, prompt or text,
        reply_markup=keyboards.force_reply(placeholder),
        reply_parameters=sending.reply_to(message.message_id),
    )  # fmt: skip
    await pending_inputs.put(
        session,
        user_id=user.id,
        chat_id=message.chat.id,
        space_id=space.id,
        kind=KINDS[action],
        payload={"prompt_message_id": sent.message_id, "tx_id": tx.id},
        expires_at=datetime.now(UTC) + PENDING_TTL,
    )


async def apply_currency(
    bot: Bot, session: AsyncSession, space: Space, user: User, tx: Transaction, code: str
) -> bool:
    """Новая валюта записи; False — валюта не поддерживается."""
    code = code.upper()
    before = tx.original_currency
    try:
        await records.set_money(session, space, tx, editor_id=user.id, code=code)
    except currency.UnsupportedCurrencyError:
        return False
    await hints.remember_currency_fix(session, space, tx, before)
    await cards.refresh_card(bot, session, space, tx)
    if tx.type == "EXPENSE":
        await notify_alert(bot, session, space, tx.source_chat_id, tx.category_id, tx.spent_at)
    return True


async def on_input(
    message: Message,
    pending: PendingInput,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    if space is None or pending.space_id != space.id:
        return
    tx = await transactions_repo.get(session, space.id, int(pending.payload.get("tx_id", 0)))
    await pending_inputs.remove(session, user.id, message.chat.id)
    if tx is None or tx.deleted_at is not None:
        await message.answer(t.ALREADY_DELETED)
        return
    text = (message.text or "").strip()
    card = message  # повторное приглашение — ответом на неудачный ввод
    match pending.kind:
        case "tx_amount":
            value = reconcile.parse_amount(expand_sums(text))
            if value is None or value <= 0:
                await ask(bot, session, user, space, card, tx, "amount", t.BAD_AMOUNT)
                return
            await records.set_money(session, space, tx, editor_id=user.id, amount=value)
            await cards.refresh_card(bot, session, space, tx)
            if tx.type == "EXPENSE":
                await notify_alert(
                    bot, session, space, tx.source_chat_id, tx.category_id, tx.spent_at
                )
        case "tx_currency":
            if not CURRENCY_RE.match(text) or not await apply_currency(
                bot, session, space, user, tx, text
            ):
                await ask(bot, session, user, space, card, tx, "curother", t.BAD_CURRENCY_CODE)
        case "tx_new_category":
            kind = records.CATEGORY_KINDS.get(tx.type, "expense")
            try:
                category = await spaces.add_category(session, space, text, kind)
            except spaces.SettingsInputError as exc:
                error = t.settings_error(exc.code, exc.value)
                await ask(bot, session, user, space, card, tx, "newcat", error)
                return
            await records.set_category(session, space, tx, category.id, user.id)
            await hints.remember_record(session, space, tx)
            await cards.refresh_card(bot, session, space, tx)
        case "tx_debt_name":
            if not text:
                await ask(bot, session, user, space, card, tx, "debtname")
                return
            catalog = await records.load_catalog(session, space)
            await records.change_type(
                session, space, catalog, tx, "debt", editor_id=user.id, counterparty=text[:60]
            )
            await hints.remember_record(session, space, tx)
            await cards.refresh_card(bot, session, space, tx)


def create_router() -> Router:
    router = Router(name="card_edit")
    router.message.register(
        on_input,
        F.text,
        ~F.text.startswith("/"),
        PendingInputFilter(*KINDS.values(), reply_to_prompt=True),
    )
    return router
