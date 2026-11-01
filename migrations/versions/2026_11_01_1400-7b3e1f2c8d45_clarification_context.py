"""clarification context

Revision ID: 7b3e1f2c8d45
Revises: 5d2a7c4e9b10
Create Date: 2026-11-01 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7b3e1f2c8d45"
down_revision: str | Sequence[str] | None = "5d2a7c4e9b10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Переспрос бота и ответ на него (SPEC 8.3); у прежних сообщений контекста нет.
    op.add_column("inbound_messages", sa.Column("clarification", sa.Text(), nullable=True))
    op.add_column(
        "inbound_messages", sa.Column("clarification_message_id", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "inbound_messages", sa.Column("answers_inbound_id", sa.BigInteger(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_inbound_messages_answers_inbound_id_inbound_messages"),
        "inbound_messages",
        "inbound_messages",
        ["answers_inbound_id"],
        ["id"],
    )
    op.create_index(
        "ix_inbound_messages_chat_id_clarification_message_id",
        "inbound_messages",
        ["chat_id", "clarification_message_id"],
        postgresql_where=sa.text("clarification_message_id IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_inbound_messages_chat_id_clarification_message_id", table_name="inbound_messages"
    )
    op.drop_constraint(
        op.f("fk_inbound_messages_answers_inbound_id_inbound_messages"),
        "inbound_messages",
        type_="foreignkey",
    )
    op.drop_column("inbound_messages", "answers_inbound_id")
    op.drop_column("inbound_messages", "clarification_message_id")
    op.drop_column("inbound_messages", "clarification")
