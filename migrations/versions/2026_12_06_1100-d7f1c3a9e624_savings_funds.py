"""savings funds: starter savings categories for existing spaces

Revision ID: d7f1c3a9e624
Revises: c4e8a2b7d915
Create Date: 2026-12-06 11:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7f1c3a9e624"
down_revision: str | Sequence[str] | None = "c4e8a2b7d915"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (ключ, emoji, is_default, ru, en, sort_order) — как DEFAULT_SAVINGS_CATEGORIES (services/spaces)
FUNDS = [
    ("cushion", "🛟", False, "Подушка безопасности", "Emergency fund", 200),
    ("savings", "🐷", False, "Накопления", "Savings", 201),
    ("investments", "📈", True, "Инвестиции", "Investments", 202),
]


def upgrade() -> None:
    """Каждому спейсу — стартовые фонды на его языке; занятое имя пропускаем (уникальность
    названия в спейсе без учёта регистра)."""
    for key, emoji, is_default, ru, en, order in FUNDS:
        op.execute(
            f"""
            INSERT INTO categories (space_id, kind, name, emoji, sort_order, is_default,
                                    is_archived, default_key)
            SELECT s.id, 'savings',
                   CASE WHEN s.language = 'en' THEN '{en}' ELSE '{ru}' END,
                   '{emoji}', {order}, {str(is_default).lower()}, false, '{key}'
            FROM spaces s
            WHERE NOT EXISTS (
                SELECT 1 FROM categories c
                WHERE c.space_id = s.id
                  AND lower(c.name) = lower(CASE WHEN s.language = 'en' THEN '{en}' ELSE '{ru}' END)
            )
            """
        )


def downgrade() -> None:
    """Фонды без записей удаляются; записи накоплений удаляет предыдущая ревизия."""
    op.execute(
        "DELETE FROM categories c WHERE c.kind = 'savings' AND c.default_key IN "
        "('cushion','savings','investments') "
        "AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.category_id = c.id)"
    )
