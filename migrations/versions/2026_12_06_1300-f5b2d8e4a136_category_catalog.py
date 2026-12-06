"""category catalog: hidden catalog categories, suggestion bookkeeping

Revision ID: f5b2d8e4a136
Revises: e3a9b5c7d1f2
Create Date: 2026-12-06 13:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f5b2d8e4a136"
down_revision: str | Sequence[str] | None = "e3a9b5c7d1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (ключ, emoji, ru, en) — как CATALOG_CATEGORIES (services/spaces), sort_order с 50
CATALOG = [
    ("pets", "🐾", "Питомцы", "Pets"),
    ("kids", "👶", "Дети", "Kids"),
    ("education", "📚", "Образование", "Education"),
    ("clothes", "👕", "Одежда", "Clothes"),
    ("beauty", "💅", "Красота", "Beauty"),
    ("sport", "🏋", "Спорт", "Sports"),
    ("travel", "✈", "Путешествия", "Travel"),
    ("telecom", "📱", "Связь и интернет", "Phone and internet"),
    ("utilities", "💡", "Коммунальные", "Utilities"),
    ("rent", "🔑", "Аренда", "Rent"),
    ("car", "🚗", "Авто", "Car"),
    ("electronics", "💻", "Техника", "Electronics"),
    ("hobby", "🎮", "Хобби", "Hobbies"),
    ("charity", "❤", "Благотворительность", "Charity"),
    ("taxes", "🧾", "Налоги и сборы", "Taxes and fees"),
    ("loans", "💳", "Кредиты", "Loans"),
    ("alcohol", "🍷", "Алкоголь", "Alcohol"),
    ("tobacco", "🚬", "Табак", "Tobacco"),
    ("insurance", "🏥", "Страховка", "Insurance"),
    ("courses", "🎓", "Курсы", "Courses"),
]
CATALOG_ORDER_START = 50
REFERENCES = (
    "transactions",
    "budget_defaults",
    "budget_limits",
    "budget_allocations",
    "alert_events",
    "space_hints",
)


def upgrade() -> None:
    op.add_column("categories", sa.Column("suggest_declined_at", sa.DateTime(timezone=True)))
    op.add_column("spaces", sa.Column("category_suggested_at", sa.DateTime(timezone=True)))
    # каждому спейсу — каталог архивом на его языке; занятое имя пропускаем (своя категория)
    for index, (key, emoji, ru, en) in enumerate(CATALOG):
        name = f"CASE WHEN s.language = 'en' THEN '{en}' ELSE '{ru}' END"
        op.execute(
            f"""
            INSERT INTO categories (space_id, kind, name, emoji, sort_order, is_default,
                                    is_archived, default_key)
            SELECT s.id, 'expense', {name}, '{emoji}', {CATALOG_ORDER_START + index}, false,
                   true, '{key}'
            FROM spaces s
            WHERE NOT EXISTS (
                SELECT 1 FROM categories c WHERE c.space_id = s.id AND lower(c.name) = lower({name})
            )
            """
        )


def downgrade() -> None:
    """Удаляются только категории каталога, которыми не пользовались."""
    keys = ", ".join(f"'{key}'" for key, *_ in CATALOG)
    unused = " ".join(
        f"AND NOT EXISTS (SELECT 1 FROM {table} r WHERE r.category_id = c.id)"
        for table in REFERENCES
    )
    op.execute(
        f"DELETE FROM categories c WHERE c.kind = 'expense' AND c.default_key IN ({keys}) "
        f"AND c.is_archived {unused}"
    )
    op.drop_column("spaces", "category_suggested_at")
    op.drop_column("categories", "suggest_declined_at")
