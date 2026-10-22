"""income categories and voice

Revision ID: 11b91e8a1fe7
Revises: 03ecd3eb9ef6
Create Date: 2026-10-22 14:55:35.299930

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "11b91e8a1fe7"
down_revision: str | Sequence[str] | None = "03ecd3eb9ef6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Стартовые доходные категории (SPEC 14.1): (emoji, name, is_default), по порядку.
INCOME_CATEGORIES = [
    ("💼", "Зарплата", False),
    ("💻", "Подработка", False),
    ("↩", "Возвраты", False),
    ("🏦", "Проценты и кэшбэк", False),
    ("💰", "Прочие доходы", True),
]


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "categories",
        sa.Column("kind", sa.Text(), server_default=sa.text("'expense'"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_categories_kind"), "categories", "kind IN ('expense','income')"
    )
    op.add_column("inbound_messages", sa.Column("voice_file_id", sa.Text(), nullable=True))

    # доходные категории во всех спейсах; если имя уже занято — пропускаем
    for index, (emoji, name, is_default) in enumerate(INCOME_CATEGORIES):
        op.execute(
            sa.text(
                "INSERT INTO categories (space_id, kind, name, emoji, sort_order, is_default) "
                "SELECT id, 'income', :name, :emoji, :sort_order, :is_default FROM spaces "
                "ON CONFLICT DO NOTHING"
            ).bindparams(name=name, emoji=emoji, sort_order=100 + index, is_default=is_default)
        )
    # сначала снимаем старое правило «категория только у расхода», иначе доходу её не присвоить
    op.drop_constraint(op.f("ck_transactions_category_by_type"), "transactions", type_="check")
    # старые доходы — в «Прочие доходы» своего спейса
    op.execute(
        """
        UPDATE transactions t SET category_id = c.id
        FROM categories c
        WHERE t.type = 'INCOME' AND t.category_id IS NULL
          AND c.space_id = t.space_id AND c.kind = 'income' AND c.is_default
        """
    )
    op.alter_column("transactions", "category_id", existing_type=sa.BigInteger(), nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column("transactions", "category_id", existing_type=sa.BigInteger(), nullable=True)
    op.execute("UPDATE transactions SET category_id = NULL WHERE type = 'INCOME'")
    op.create_check_constraint(
        op.f("ck_transactions_category_by_type"),
        "transactions",
        "(type = 'EXPENSE') = (category_id IS NOT NULL)",
    )
    op.execute(
        "DELETE FROM categories c WHERE c.kind = 'income' AND NOT EXISTS ("
        "SELECT 1 FROM budget_limits l WHERE l.category_id = c.id)"
    )
    op.drop_column("inbound_messages", "voice_file_id")
    op.drop_constraint(op.f("ck_categories_kind"), "categories", type_="check")
    op.drop_column("categories", "kind")
