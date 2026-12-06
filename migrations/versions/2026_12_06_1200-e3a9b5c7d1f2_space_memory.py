"""space memory: space_hints and currency_aliases

Revision ID: e3a9b5c7d1f2
Revises: d7f1c3a9e624
Create Date: 2026-12-06 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3a9b5c7d1f2"
down_revision: str | Sequence[str] | None = "d7f1c3a9e624"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "space_hints",
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("category_id", sa.BigInteger(), nullable=True),
        sa.Column("hits", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], name=op.f("fk_space_hints_category_id_categories")
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["spaces.id"], name=op.f("fk_space_hints_space_id_spaces")
        ),
        sa.PrimaryKeyConstraint("space_id", "key", name=op.f("pk_space_hints")),
    )
    op.create_table(
        "currency_aliases",
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("from_code", sa.CHAR(length=3), nullable=False),
        sa.Column("to_code", sa.CHAR(length=3), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["spaces.id"], name=op.f("fk_currency_aliases_space_id_spaces")
        ),
        sa.PrimaryKeyConstraint("space_id", "from_code", name=op.f("pk_currency_aliases")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("currency_aliases")
    op.drop_table("space_hints")
