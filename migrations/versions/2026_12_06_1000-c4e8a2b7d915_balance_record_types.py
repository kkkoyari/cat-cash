"""transactions: ADJUSTMENT, SAVING, DEBT with direction and counterparty; savings categories

Revision ID: c4e8a2b7d915
Revises: b81d4f6a2c93
Create Date: 2026-12-06 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e8a2b7d915"
down_revision: str | Sequence[str] | None = "b81d4f6a2c93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("transactions", sa.Column("direction", sa.Text(), nullable=True))
    op.add_column("transactions", sa.Column("counterparty", sa.Text(), nullable=True))
    op.alter_column("transactions", "category_id", existing_type=sa.BigInteger(), nullable=True)
    op.drop_constraint(op.f("ck_transactions_type"), "transactions", type_="check")
    op.create_check_constraint(
        op.f("ck_transactions_type"),
        "transactions",
        "type IN ('EXPENSE','INCOME','SAVING','DEBT','ADJUSTMENT')",
    )
    op.create_check_constraint(
        op.f("ck_transactions_direction"), "transactions", "direction IN ('in','out')"
    )
    op.create_check_constraint(
        op.f("ck_transactions_direction_by_type"),
        "transactions",
        "(type IN ('EXPENSE','INCOME')) = (direction IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transactions_category_by_type"),
        "transactions",
        "(type IN ('DEBT','ADJUSTMENT')) = (category_id IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transactions_counterparty_by_type"),
        "transactions",
        "(type = 'DEBT') = (counterparty IS NOT NULL)",
    )
    op.drop_constraint(op.f("ck_categories_kind"), "categories", type_="check")
    op.create_check_constraint(
        op.f("ck_categories_kind"), "categories", "kind IN ('expense','income','savings')"
    )
    op.drop_constraint(op.f("ck_inbound_messages_result_kind"), "inbound_messages", type_="check")
    op.create_check_constraint(
        op.f("ck_inbound_messages_result_kind"),
        "inbound_messages",
        "result_kind IN ('transaction','allocation','question','set_balance','unclear','multiple')",
    )


def downgrade() -> None:
    """Downgrade schema. Записи новых типов и фонды удаляются: в старой схеме им нет места."""
    op.execute("DELETE FROM transactions WHERE type NOT IN ('EXPENSE','INCOME')")
    op.execute(
        "DELETE FROM budget_defaults WHERE category_id IN "
        "(SELECT id FROM categories WHERE kind = 'savings')"
    )
    op.execute("DELETE FROM categories WHERE kind = 'savings'")
    op.execute(
        "UPDATE inbound_messages SET result_kind = 'question' WHERE result_kind = 'set_balance'"
    )
    op.drop_constraint(op.f("ck_inbound_messages_result_kind"), "inbound_messages", type_="check")
    op.create_check_constraint(
        op.f("ck_inbound_messages_result_kind"),
        "inbound_messages",
        "result_kind IN ('transaction','allocation','question','unclear','multiple')",
    )
    op.drop_constraint(op.f("ck_categories_kind"), "categories", type_="check")
    op.create_check_constraint(
        op.f("ck_categories_kind"), "categories", "kind IN ('expense','income')"
    )
    for name in ("counterparty_by_type", "category_by_type", "direction_by_type", "direction"):
        op.drop_constraint(op.f(f"ck_transactions_{name}"), "transactions", type_="check")
    op.drop_constraint(op.f("ck_transactions_type"), "transactions", type_="check")
    op.create_check_constraint(
        op.f("ck_transactions_type"), "transactions", "type IN ('EXPENSE','INCOME')"
    )
    op.alter_column("transactions", "category_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_column("transactions", "counterparty")
    op.drop_column("transactions", "direction")
