"""Вопрос сверки баланса: текст и кнопки (specs/v2.md В19)."""

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, keyboards
from catcash.db.models import Space
from catcash.i18n import Texts
from catcash.services import reconcile


async def question(
    session: AsyncSession, space: Space, target: Decimal, t: Texts
) -> tuple[str, Any]:
    """«В боте X, у вас Y — на Z больше/меньше» + кнопки с суммой, или «Баланс сходится»."""
    found = await reconcile.gap(session, space, target)
    if found.diff == 0:
        return t.BALANCE_MATCHES, None
    base = space.base_currency
    diff = formatting.money(abs(found.diff), base, t)
    text = t.reconcile_question(
        formatting.money(found.current, base, t),
        formatting.money(found.target, base, t),
        diff,
        more=found.diff > 0,
    )
    return text, keyboards.reconcile(str(found.target), found.diff > 0, diff, t)
