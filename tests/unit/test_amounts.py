"""Суммы выражением: «100+50+200» → 350 (SPEC 7.4, 8.10)."""

from decimal import Decimal

import pytest

from catcash.amounts import evaluate, expand_sums
from catcash.llm import parser
from tests.fakes import FakeLLM
from tests.unit.test_parser import CTX


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("100+50+200", "350"),
        ("100 + 50 + 200", "350"),
        ("40 000", "40000"),
        ("40 000 + 5 000", "45000"),  # тысячи через пробел и неразрывный пробел
        ("20,5+0.5", "21"),
        ("10.005", None),  # больше двух знаков после запятой — не сумма
        ("300-50", "250"),
        ("100 − 20", "80"),  # знак минуса
        ("100 – 20", "80"),  # короткое тире с телефона
        ("10-20", "-10"),  # отрицательное — решает вызывающий
        ("1,234", None),
        ("100+", None),
        ("+5", None),
        ("2*3", None),
        ("(1+2)", None),
        ("__import__('os')", None),
        ("", None),
    ],
)
def test_evaluate(text, value):
    result = evaluate(text)
    assert result == (Decimal(value) if value is not None else None)


@pytest.mark.parametrize(
    ("text", "expanded"),
    [
        ("такси 100+50", "такси 150"),
        ("groceries 100 + 50.5", "groceries 150.5"),
        ("+100+50 еда", "+150 еда"),  # добавка: ведущий «+» остаётся знаком
        ("такси 100+50, кафе 30", "такси 150, кафе 30"),
        ("+50000 зарплата", "+50000 зарплата"),
        ("2026-10-13 такси 300", "2026-10-13 такси 300"),  # минус в тексте — это даты
        ("такси 300-50", "такси 300-50"),
        ("хлеб 80, молоко 120", "хлеб 80, молоко 120"),
        ("v2+3", "v2+3"),
    ],
)
def test_expand_sums(text, expanded):
    assert expand_sums(text) == expanded


async def test_model_gets_the_sum_not_the_expression():
    llm = FakeLLM()
    llm.answer("продукты 350", intent="expense", amount=350, category="Продукты")
    outcome, _ = await parser.parse_message(llm, "m", CTX, "продукты 100+50+200")
    assert (outcome.kind, outcome.parsed.amount) == ("record", Decimal("350.00"))
    assert llm.calls[0]["text"] == "продукты 350"
