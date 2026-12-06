"""Курсы и конвертация (SPEC 9)."""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Space
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import rates as rates_repo
from catcash.repositories import transactions as transactions_repo

log = logging.getLogger(__name__)

CENT = Decimal("0.01")
RATE_PLACES = Decimal("0.00000001")  # numeric(18,8)


class UnsupportedCurrencyError(Exception):
    def __init__(self, currency: str) -> None:
        super().__init__(currency)
        self.currency = currency


class RateProvider(Protocol):
    source: str

    async def fetch_latest(self) -> tuple[date, dict[str, Decimal]]:
        """(дата курсов, {валюта: сколько её за 1 USD})."""
        ...


class OpenErApiProvider:
    """open.er-api.com: база USD, без ключа, обновление раз в сутки."""

    source = "open.er-api.com"

    def __init__(
        self, url: str, timeout: float = 10, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.transport = transport  # для тестов

    async def fetch_latest(self) -> tuple[date, dict[str, Decimal]]:
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            response = await client.get(self.url)
            response.raise_for_status()
            data = response.json(parse_float=Decimal)
        if data.get("result") != "success" or data.get("base_code") != "USD":
            raise ValueError(f"unexpected FX response: {data.get('result')}")
        rate_date = datetime.fromtimestamp(int(data["time_last_update_unix"]), UTC).date()
        rates = {
            code.upper(): Decimal(str(value))
            for code, value in data["rates"].items()
            if len(code) == 3 and Decimal(str(value)) > 0
        }
        return rate_date, rates


async def refresh_rates(session: AsyncSession, provider: RateProvider) -> tuple[date, int]:
    rate_date, rates = await provider.fetch_latest()
    rates.setdefault("USD", Decimal(1))
    await rates_repo.upsert_many(session, rate_date, rates, provider.source)
    return rate_date, len(rates)


async def has_rates_for(session: AsyncSession, day: date) -> bool:
    latest = await rates_repo.latest_date(session)
    return latest is not None and latest >= day


async def supported_currencies(session: AsyncSession) -> frozenset[str]:
    """Валюты из последней загрузки курсов (SPEC 9)."""
    latest = await rates_repo.latest_date(session)
    if latest is None:
        return frozenset()
    return frozenset(await rates_repo.quotes_on(session, latest))


async def cross_rate(session: AsyncSession, source: str, target: str, on_date: date) -> Decimal:
    """1 source = rate target на дату: usd_target / usd_source."""
    if source == target:
        return Decimal(1)
    usd_source = await rates_repo.usd_rate(session, source, on_date)
    if usd_source is None:
        raise UnsupportedCurrencyError(source)
    usd_target = await rates_repo.usd_rate(session, target, on_date)
    if usd_target is None:
        raise UnsupportedCurrencyError(target)
    return (usd_target / usd_source).quantize(RATE_PLACES, ROUND_HALF_UP)


@dataclass(frozen=True)
class Conversion:
    rate: Decimal  # 1 original = rate base
    base_amount: Decimal
    rate_date: date


def base_amount(amount: Decimal, rate: Decimal) -> Decimal:
    return (amount * rate).quantize(CENT, ROUND_HALF_UP)


async def convert(
    session: AsyncSession, amount: Decimal, currency: str, base_currency: str, on_date: date
) -> Conversion:
    rate = await cross_rate(session, currency, base_currency, on_date)
    return Conversion(rate, base_amount(amount, rate), on_date)


# Валюта личного бюджета по языку Telegram — для экрана «Всё верно?» (specs/v2.md, В2)
LANGUAGE_CURRENCIES = {
    "ru": "RUB",
    "uk": "UAH",
    "be": "BYN",
    "ka": "GEL",
    "hy": "AMD",
    "kk": "KZT",
    "en": "USD",
}


async def guess_currency(session: AsyncSession, language_code: str | None, default: str) -> str:
    code = LANGUAGE_CURRENCIES.get((language_code or "").split("-")[0].lower())
    if code is None or not await is_known(session, code):
        return default
    return code


async def is_known(session: AsyncSession, code: str) -> bool:
    """Валюта есть в последней загрузке курсов. Пока курсов нет — проверяем только формат."""
    supported = await supported_currencies(session)
    return not supported or code in supported


async def count_records(session: AsyncSession, space_id: int) -> int:
    return await transactions_repo.count_live(
        session, space_id
    ) + await budgets_repo.count_live_allocations(session, space_id)


async def change_base_currency(session: AsyncSession, space: Space, new_base: str) -> int:
    """Новая базовая валюта: base_amount и exchange_rate всех транзакций и добавок пересчитываются
    по курсу на их rate_date (SPEC 8.10). Всё в транзакции вызывающего; при отсутствии курса —
    UnsupportedCurrencyError, и вызывающий откатывает транзакцию.
    """
    rates: dict[tuple[str, date], Decimal] = {}

    async def rate_for(code: str, on_date: date) -> Decimal:
        key = (code, on_date)
        if key not in rates:
            rates[key] = await cross_rate(session, code, new_base, on_date)
        return rates[key]

    for tx in await transactions_repo.list_all(session, space.id):
        rate = await rate_for(tx.original_currency.strip(), tx.rate_date)
        tx.exchange_rate = rate
        tx.base_amount = base_amount(tx.original_amount, rate)
    for allocation in await budgets_repo.list_allocations(session, space.id):
        on_date = allocation.created_at.astimezone(UTC).date()
        rate = await rate_for(allocation.original_currency.strip(), on_date)
        allocation.exchange_rate = rate
        allocation.base_amount = base_amount(allocation.original_amount, rate)
    space.base_currency = new_base
    await session.flush()
    return await count_records(session, space.id)
