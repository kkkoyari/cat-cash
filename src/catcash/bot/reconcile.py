"""Вопрос сверки баланса: текст и кнопки (specs/v2.md В19)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards
from catcash.db.models import Space
from catcash.i18n import Texts
from catcash.services import currency, reconcile


def parts_text(parts: list[reconcile.Converted], base: str, t: Texts) -> str | None:
    """Названные суммы с пересчётом: «• 200 USD ≈ 18 400 RUB» … «Всего 18 790 RUB».

    None — одна сумма в базовой валюте, расписывать нечего.
    """
    if len(parts) < 2 and all(p.part.currency in (None, base) for p in parts):
        return None
    lines = []
    for item in parts:
        code = item.part.currency or base
        line = "• " + formatting.money(item.part.amount, code, t)
        if code != base:
            line += " ≈ " + formatting.money(item.base_amount, base, t)
        lines.append(line)
    total = formatting.money(sum((p.base_amount for p in parts), Decimal(0)), base, t)
    return t.balance_parts(lines, total)


async def question(
    session: AsyncSession,
    space: Space,
    target: Decimal,
    t: Texts,
    parts: list[reconcile.Converted] | None = None,
) -> tuple[str, Any]:
    """«В боте X, у вас Y — на Z больше/меньше» + кнопки с суммой, или «Баланс сходится».

    parts — суммы, из которых сложился target: показываются над вопросом.
    """
    found = await reconcile.gap(session, space, target)
    base = space.base_currency
    head = parts_text(parts, base, t) if parts else None
    if found.diff == 0:
        text = t.BALANCE_MATCHES
        return (f"{head}\n\n{text}" if head else text), None
    diff = formatting.money(abs(found.diff), base, t)
    text = t.reconcile_question(
        formatting.money(found.current, base, t),
        formatting.money(found.target, base, t),
        diff,
        more=found.diff > 0,
    )
    if head:
        text = f"{head}\n\n{text}"
    return text, keyboards.reconcile(str(found.target), found.diff > 0, diff, t)


async def question_for_parts(
    session: AsyncSession, space: Space, parts: list[reconcile.Part], now: datetime, t: Texts
) -> tuple[str, Any]:
    """Суммы в разных валютах → в базовую по сегодняшнему курсу, сложить и спросить."""
    try:
        converted = await reconcile.to_base(session, space, parts, now)
    except currency.UnsupportedCurrencyError as exc:
        return t.unknown_currency(exc.currency), None
    target = sum((c.base_amount for c in converted), Decimal(0))
    return await question(session, space, target, t, converted)
