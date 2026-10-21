"""Карточки и форматирование сумм (SPEC 8.4)."""

from datetime import date
from decimal import Decimal

from catcash.db.models import Category, Transaction

NBSP = " "
MONTHS_SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")


def amount(value: Decimal) -> str:
    """1 200 · 1 200,50 · −3 200: тысячи через неразрывный пробел, копейки — если не нулевые."""
    sign = "−" if value < 0 else ""
    value = abs(value).quantize(Decimal("0.01"))
    whole, cents = divmod(value, 1)
    text = f"{int(whole):,}".replace(",", NBSP)
    if cents:
        text += "," + f"{cents:.2f}"[2:]
    return sign + text


def money(value: Decimal, currency: str) -> str:
    return f"{amount(value)} {currency}"


def day(value: date, today: date) -> str:
    if value == today:
        return "сегодня"
    if (today - value).days == 1:
        return "вчера"
    label = f"{value.day} {MONTHS_SHORT[value.month - 1]}"
    return label if value.year == today.year else f"{label} {value.year}"


def category_label(category: Category | None) -> str:
    if category is None:
        return ""
    return f"{category.emoji} {category.name}".strip()


def transaction_card(
    tx: Transaction,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    local_day: date,
    today: date,
    extra_balance: Decimal | None = None,
    editor: str | None = None,
) -> str:
    original = money(tx.original_amount, tx.original_currency)
    note = f"«{tx.note}»" if tx.note else None
    if tx.type == "EXPENSE":
        parts = [f"✅ {original}", category_label(category), note, day(local_day, today)]
    else:
        when = day(local_day, today) if local_day != today else None
        parts = [f"💰 Доход {original}", note, when]
    lines = [" · ".join(p for p in parts if p) + f" — {author}"]
    if tx.original_currency != base_currency:
        lines.append(f"   ≈ {money(tx.base_amount, base_currency)}")
    if tx.type == "INCOME" and extra_balance is not None:
        lines.append(f"   Экстра-баланс: {money(extra_balance, base_currency)}")
    if editor:
        lines.append(f"✏ изменил(а) {editor}")
    return "\n".join(lines)


def deleted_card(name: str) -> str:
    return f"🗑 Удалено — {name}"
