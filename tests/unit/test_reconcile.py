"""Сумма для сверки баланса (specs/v2.md В19)."""

from decimal import Decimal

import pytest

from catcash.services.reconcile import Part, parse_amount, parse_parts


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("152000", Decimal("152000.00")),
        ("152 000", Decimal("152000.00")),
        ("152 000,50", Decimal("152000.50")),
        ("152к", Decimal("152000.00")),
        ("1.5k", Decimal("1500.00")),
        ("0", Decimal("0.00")),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["", "много", "-300", "12 рублей", "1e9"])
def test_parse_amount_rejects(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("152 000", [Part(Decimal("152000.00"))]),
        ("60 + 200$ + 200 EGP", [Part(Decimal("60.00")), Part(Decimal("200.00"), "USD"),
                                 Part(Decimal("200.00"), "EGP")]),
        ("$200", [Part(Decimal("200.00"), "USD")]),
        ("200 usd + 1,5к", [Part(Decimal("200.00"), "USD"), Part(Decimal("1500.00"))]),
        ("50 € + 10₾", [Part(Decimal("50.00"), "EUR"), Part(Decimal("10.00"), "GEL")]),
    ],
)  # fmt: skip
def test_parse_parts(text, expected):
    """Несколько сумм в разных валютах (сверка баланса, В19): код или знак валюты."""
    assert parse_parts(text) == expected


@pytest.mark.parametrize(
    "text", ["", "много", "60 рублей + 200 баксов", "200 USDT", "€5 EUR", "100 +", "-5"]
)
def test_parse_parts_needs_llm(text):
    assert parse_parts(text) is None
