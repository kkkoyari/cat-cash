"""inbound_messages.wait_message_id -> reply_message_id («Записываю…»)

Revision ID: b81d4f6a2c93
Revises: a3c9e5f1d702
Create Date: 2026-12-05 21:30:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b81d4f6a2c93"
down_revision: str | Sequence[str] | None = "a3c9e5f1d702"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column("inbound_messages", "wait_message_id", new_column_name="reply_message_id")


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column("inbound_messages", "reply_message_id", new_column_name="wait_message_id")
