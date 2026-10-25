from datetime import UTC, date, datetime
from decimal import Decimal

from catcash.bot import formatting
from catcash.db.models import Category, Transaction
from catcash.i18n import ru as RU

NBSP = " "
TODAY = date(2026, 10, 21)


def test_amount():
    assert formatting.amount(Decimal("1200"), RU) == f"1{NBSP}200"
    assert formatting.amount(Decimal("1200.50"), RU) == f"1{NBSP}200,50"
    assert formatting.amount(Decimal("1000000.00"), RU) == f"1{NBSP}000{NBSP}000"
    assert formatting.amount(Decimal("-3200"), RU) == f"−3{NBSP}200"
    assert formatting.amount(Decimal("0.05"), RU) == "0,05"


def test_day():
    assert formatting.day(TODAY, TODAY, RU) == "сегодня"
    assert formatting.day(date(2026, 10, 20), TODAY, RU) == "вчера"
    assert formatting.day(date(2026, 10, 13), TODAY, RU) == "13 окт"
    assert formatting.day(date(2025, 12, 31), TODAY, RU) == "31 дек 2025"


def tx(**fields) -> Transaction:
    base = dict(
        type="EXPENSE", original_amount=Decimal("1200"), original_currency="RUB",
        base_amount=Decimal("1200"), note="такси", spent_at=datetime(2026, 10, 20, tzinfo=UTC),
    )  # fmt: skip
    return Transaction(**(base | fields))


def test_expense_card_matches_spec():
    card = formatting.transaction_card(
        tx(),
        RU,
        category=Category(emoji="🚕", name="Транспорт"),
        author="Герман",
        base_currency="RUB",
        local_day=date(2026, 10, 20),
        today=TODAY,
    )
    assert card == f"✅ 1{NBSP}200 RUB · 🚕 Транспорт · «такси» · вчера — Герман"


def test_foreign_expense_card_shows_base_amount():
    card = formatting.transaction_card(
        tx(original_amount=Decimal("50"), original_currency="GEL", base_amount=Decimal("1650")),
        RU,
        category=Category(emoji="🍽", name="Кафе и рестораны"),
        author="Герман",
        base_currency="RUB",
        local_day=TODAY,
        today=TODAY,
    )
    assert card.splitlines()[1] == f"   ≈ 1{NBSP}650 RUB"


def test_income_card_with_extra_balance_and_editor():
    card = formatting.transaction_card(
        tx(type="INCOME", original_amount=Decimal("50000"), note="зарплата"),
        RU,
        category=Category(emoji="💼", name="Зарплата"),
        author="Герман",
        base_currency="RUB",
        local_day=TODAY,
        today=TODAY,
        extra_balance=Decimal("98000"),
        editor="Вика",
    )
    assert card.splitlines() == [
        f"💰 Доход 50{NBSP}000 RUB · 💼 Зарплата · «зарплата» — Герман",
        f"   Экстра-баланс: 98{NBSP}000 RUB",
        "✏ изменил(а) Вика",
    ]
