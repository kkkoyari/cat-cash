"""Сумма для сверки баланса (specs/v2.md В19)."""

from decimal import Decimal

import pytest

from catcash.services.reconcile import parse_amount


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
