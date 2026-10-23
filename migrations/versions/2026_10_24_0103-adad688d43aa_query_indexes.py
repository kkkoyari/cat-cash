"""query indexes

Revision ID: adad688d43aa
Revises: 11b91e8a1fe7
Create Date: 2026-10-24 01:03:10.461749

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "adad688d43aa"
down_revision: str | Sequence[str] | None = "11b91e8a1fe7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIVE = "deleted_at IS NULL"

# Индексы под запросы, которые раньше шли полным просмотром таблицы (журнал решений, SPEC 15):
# (имя, таблица, колонки, условие частичного индекса).
INDEXES = [
    ("ix_transactions_source_chat_id_source_message_id", "transactions",
     ["source_chat_id", "source_message_id"], LIVE),
    ("ix_transactions_source_chat_id_bot_message_id", "transactions",
     ["source_chat_id", "bot_message_id"], LIVE),
    ("ix_transactions_space_id_created_at", "transactions", ["space_id", "created_at", "id"], LIVE),
    ("ix_budget_allocations_source_chat_id_source_message_id", "budget_allocations",
     ["source_chat_id", "source_message_id"], LIVE),
    ("ix_budget_allocations_source_chat_id_bot_message_id", "budget_allocations",
     ["source_chat_id", "bot_message_id"], LIVE),
    ("ix_budget_allocations_budget_period_id", "budget_allocations", ["budget_period_id"], LIVE),
    ("ix_budget_allocations_space_id_created_at", "budget_allocations",
     ["space_id", "created_at", "id"], LIVE),
    ("ix_inbound_messages_id_pending", "inbound_messages", ["id"], "status = 'pending'"),
    ("ix_space_members_user_id", "space_members", ["user_id"], None),
]  # fmt: skip


def upgrade() -> None:
    """Upgrade schema."""
    for name, table, columns, where in INDEXES:
        op.create_index(name, table, columns, postgresql_where=sa.text(where) if where else None)


def downgrade() -> None:
    """Downgrade schema."""
    for name, table, _columns, _where in reversed(INDEXES):
        op.drop_index(name, table_name=table)
