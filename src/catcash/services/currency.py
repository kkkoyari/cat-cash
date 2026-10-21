"""Конвертация и курсы. Этап 2 — только базовая валюта; курсы — этап 3 (SPEC 9)."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

CENT = Decimal("0.01")


class UnsupportedCurrencyError(Exception):
    pass


@dataclass(frozen=True)
class Conversion:
    rate: Decimal  # 1 original = rate base
    base_amount: Decimal
    rate_date: date


async def convert(
    session: AsyncSession, amount: Decimal, currency: str, base_currency: str, on_date: date
) -> Conversion:
    if currency != base_currency:
        raise UnsupportedCurrencyError(currency)
    return Conversion(Decimal(1), amount.quantize(CENT, ROUND_HALF_UP), on_date)


async def supported_currencies(session: AsyncSession) -> frozenset[str] | None:
    """None — валюты кроме базовой пока не поддерживаются (до этапа 3)."""
    return None
