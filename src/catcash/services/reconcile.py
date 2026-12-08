"""Сверка баланса: человек называет, сколько денег на самом деле (specs/v2.md В19). Без aiogram.

До нажатия кнопки ничего не сохраняется; разница пересчитывается в момент нажатия.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Space, Transaction
from catcash.repositories import transactions as transactions_repo
from catcash.services import budgets, currency, records, timeutil

CENT = Decimal("0.01")
MAX_BALANCE = Decimal("100000000000")
# «152000», «152 000», «152 000,50», «152к», «1.5k», «-300»
AMOUNT_RE = re.compile(r"^\s*(-?\d[\d\s ]*(?:[.,]\d+)?)\s*([кk])?\s*$", re.IGNORECASE)

# действие кнопки → тип записи
ACTIONS = ("income", "expense", "adjust")


class ReconcileError(Exception):
    """Кнопка больше не подходит: разница сменила знак или стала нулевой."""


def parse_amount(text: str) -> Decimal | None:
    """Сумма из /balance и ответа на «Сколько денег у вас сейчас?»; None — не число."""
    match = AMOUNT_RE.match(text or "")
    if match is None:
        return None
    digits = re.sub(r"[\s ]", "", match.group(1)).replace(",", ".")
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    if match.group(2):
        value *= 1000
    value = value.quantize(CENT)
    return value if 0 <= value <= MAX_BALANCE else None


# «200$», «$200», «200 USD», «200 egp» — валюта кодом или знаком; слова («баксов») — через LLM
SYMBOLS = {"$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP", "₾": "GEL", "₸": "KZT", "₴": "UAH",
           "₺": "TRY", "֏": "AMD"}  # fmt: skip
_SYMBOL = "[" + "".join(SYMBOLS) + "]"
PART_RE = re.compile(
    rf"^\s*(?P<pre>{_SYMBOL})?\s*(?P<num>\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?P<k>[кk])?"
    rf"\s*(?:(?P<post>{_SYMBOL})|(?P<code>[a-z]{{3}}))?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Part:
    """Одна из сумм, которые человек назвал при сверке; currency None — базовая валюта."""

    amount: Decimal
    currency: str | None = None


def parse_parts(text: str) -> list[Part] | None:
    """«60000 + 200$ + 200 EGP» из /balance и ответа на «Сколько денег у вас сейчас?».

    None — не разобрать без модели (слова вместо кодов, лишний текст).
    """
    chunks = [c for c in re.split(r"\s*\+\s*", (text or "").strip())]
    if not chunks or any(not c for c in chunks):
        return None
    parts: list[Part] = []
    for chunk in chunks:
        match = PART_RE.match(chunk)
        if match is None or (match["pre"] and (match["post"] or match["code"])):
            return None
        digits = re.sub(r"[\s\u00a0]", "", match["num"]).replace(",", ".")
        try:
            value = Decimal(digits)
        except InvalidOperation:
            return None
        if match["k"]:
            value *= 1000
        symbol = match["pre"] or match["post"]
        code = SYMBOLS[symbol] if symbol else (match["code"] or "").upper() or None
        parts.append(Part(value.quantize(CENT), code))
    if sum(p.amount for p in parts) > MAX_BALANCE:
        return None
    return parts


@dataclass(frozen=True)
class Converted:
    part: Part
    base_amount: Decimal  # в базовой валюте спейса по сегодняшнему курсу


async def to_base(
    session: AsyncSession, space: Space, parts: list[Part], now: datetime
) -> list[Converted]:
    """Каждая сумма — в базовой валюте по сегодняшнему курсу.

    currency.UnsupportedCurrencyError — для какой-то валюты нет курса.
    """
    today = timeutil.local_date(now, space.timezone)
    result = []
    for part in parts:
        if not part.currency or part.currency == space.base_currency:
            result.append(Converted(part, part.amount))
            continue
        conversion = await currency.convert(
            session, part.amount, part.currency, space.base_currency, today
        )
        result.append(Converted(part, conversion.base_amount))
    return result


@dataclass(frozen=True)
class Gap:
    current: Decimal  # баланс в боте
    target: Decimal  # сколько на самом деле
    diff: Decimal  # target − current


async def gap(session: AsyncSession, space: Space, target: Decimal) -> Gap:
    current = await budgets.balance(session, space.id)
    return Gap(current, target, target - current)


async def record(
    session: AsyncSession,
    space: Space,
    *,
    action: str,
    target: Decimal,
    author_id: int,
    note: str,
    chat_id: int,
    now: datetime,
) -> Transaction:
    """Записать разницу: доходом, расходом или корректировкой (ADJUSTMENT).

    ReconcileError — разница успела стать нулевой или сменить знак (кнопка устарела).
    """
    found = await gap(session, space, target)
    if found.diff == 0 or (action == "income" and found.diff < 0):
        raise ReconcileError
    if action == "expense" and found.diff > 0:
        raise ReconcileError
    values: dict = {"category_id": None, "direction": None}
    if action == "adjust":
        tx_type = "ADJUSTMENT"
        values["direction"] = "in" if found.diff > 0 else "out"
    else:
        tx_type = "INCOME" if action == "income" else "EXPENSE"
        kind = "income" if action == "income" else "expense"
        values["category_id"] = (await records.load_catalog(session, space)).default(kind).id
    await budgets.ensure_period_for(session, space, now, now)
    return await transactions_repo.create(
        session,
        space_id=space.id,
        user_id=author_id,
        type=tx_type,
        original_amount=abs(found.diff),
        original_currency=space.base_currency,
        exchange_rate=Decimal(1),
        base_amount=abs(found.diff),
        rate_date=timeutil.local_date(now, space.timezone),
        note=note,
        raw_text=note,
        spent_at=now,
        message_sent_at=now,
        source_chat_id=chat_id,
        **values,
    )
