"""Память спейса (specs/v2.md В8): человек поправил тип, категорию или валюту записи —
в следующий раз бот сделает так же. Без aiogram."""

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Space, Transaction
from catcash.llm.parser import hint_key
from catcash.repositories import hints as hints_repo
from catcash.repositories import inbound as inbound_repo


async def remember_record(session: AsyncSession, space: Space, tx: Transaction) -> None:
    """Тип и категория записи — подсказка для её заметки."""
    key = hint_key(tx.note)
    if key is None or tx.type not in ("EXPENSE", "INCOME", "SAVING", "DEBT"):
        return
    await hints_repo.upsert_hint(session, space.id, key, tx.type, tx.category_id)


async def remember_currency(
    session: AsyncSession, space: Space, model_code: str | None, chosen: str
) -> None:
    """Модель вернула model_code, человек выбрал chosen: «рубли» здесь — BYN.
    Исправили обратно (chosen == model_code) — алиас снимается."""
    if not model_code:
        return
    if model_code == chosen:
        await hints_repo.delete_alias(session, space.id, model_code)
        return
    await hints_repo.upsert_alias(session, space.id, model_code, chosen)


async def model_currency(session: AsyncSession, space: Space, tx: Transaction) -> str | None:
    """Валюта, которую вернула модель для записи (не взятая по умолчанию) — для алиаса."""
    if tx.inbound_message_id is None:
        return None
    inbound = await inbound_repo.get(session, space.id, tx.inbound_message_id)
    data = inbound.llm_response if inbound is not None else None
    code = data.get("currency") if isinstance(data, dict) else None
    return code.strip().upper() if isinstance(code, str) and code.strip() else None


async def remember_currency_fix(
    session: AsyncSession, space: Space, tx: Transaction, before: str
) -> None:
    """Валюта записи сменилась с before — запомнить, если before назвала модель."""
    chosen = tx.original_currency.strip()
    if chosen != before.strip():
        await remember_currency(session, space, await model_currency(session, space, tx), chosen)
