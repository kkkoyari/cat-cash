"""Курсы валют: общая таблица без space_id, строки (USD, quote, rate, rate_date) — SPEC 9."""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import CurrencyRate

BASE = "USD"


async def upsert_many(
    session: AsyncSession, rate_date: date, rates: dict[str, Decimal], source: str
) -> None:
    if not rates:
        return
    rows = [
        {"base": BASE, "quote": quote, "rate": rate, "rate_date": rate_date, "source": source}
        for quote, rate in rates.items()
    ]
    stmt = insert(CurrencyRate).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[CurrencyRate.base, CurrencyRate.quote, CurrencyRate.rate_date],
        set_={"rate": stmt.excluded.rate, "source": stmt.excluded.source, "fetched_at": func.now()},
    )
    await session.execute(stmt)


async def latest_date(session: AsyncSession) -> date | None:
    stmt = select(func.max(CurrencyRate.rate_date)).where(CurrencyRate.base == BASE)
    return (await session.execute(stmt)).scalar_one_or_none()


async def quotes_on(session: AsyncSession, rate_date: date) -> set[str]:
    stmt = select(CurrencyRate.quote).where(
        CurrencyRate.base == BASE, CurrencyRate.rate_date == rate_date
    )
    return set((await session.execute(stmt)).scalars())


async def usd_rate(session: AsyncSession, quote: str, on_date: date) -> Decimal | None:
    """1 USD = rate quote: последняя строка с rate_date ≤ on_date, иначе самая ранняя."""
    before = (
        select(CurrencyRate.rate)
        .where(
            CurrencyRate.base == BASE,
            CurrencyRate.quote == quote,
            CurrencyRate.rate_date <= on_date,
        )
        .order_by(CurrencyRate.rate_date.desc())
        .limit(1)
    )
    rate = (await session.execute(before)).scalar_one_or_none()
    if rate is not None:
        return rate
    earliest = (
        select(CurrencyRate.rate)
        .where(CurrencyRate.base == BASE, CurrencyRate.quote == quote)
        .order_by(CurrencyRate.rate_date)
        .limit(1)
    )
    return (await session.execute(earliest)).scalar_one_or_none()
