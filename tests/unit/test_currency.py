from datetime import date
from decimal import Decimal

import httpx
import pytest

from catcash.services import currency

SAMPLE = {
    "result": "success",
    "base_code": "USD",
    "time_last_update_unix": 1792540952,  # Wed, 21 Oct 2026 00:02:32 UTC
    "rates": {"USD": 1, "RUB": 82.571905, "GEL": 2.59675, "EUR": 0.89075, "XXXX": 1, "ZZZ": 0},
}


def provider(payload, status=200) -> currency.OpenErApiProvider:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    return currency.OpenErApiProvider("https://fx.test/latest/USD", transport=transport)


async def test_open_er_api_parsing():
    rate_date, rates = await provider(SAMPLE).fetch_latest()
    assert rate_date == date(2026, 10, 21)
    assert rates["RUB"] == Decimal("82.571905")  # без потерь float
    assert set(rates) == {"USD", "RUB", "GEL", "EUR"}  # не ISO и нулевые курсы отброшены


async def test_open_er_api_errors():
    with pytest.raises(ValueError):
        await provider(SAMPLE | {"result": "error"}).fetch_latest()
    with pytest.raises(httpx.HTTPStatusError):
        await provider(SAMPLE, status=503).fetch_latest()


def test_base_amount_rounding():
    assert currency.base_amount(Decimal("50"), Decimal("33.00000000")) == Decimal("1650.00")
    assert currency.base_amount(Decimal("0.05"), Decimal("0.5")) == Decimal("0.03")  # HALF_UP
