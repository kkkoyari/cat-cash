"""space topic

Revision ID: 49a6d1c489eb
Revises: adad688d43aa
Create Date: 2026-10-24 18:04:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "49a6d1c489eb"
down_revision: str | Sequence[str] | None = "adad688d43aa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Рабочий топик группы с топиками (SPEC 14.2); у существующих спейсов — не выбран.
    op.add_column("spaces", sa.Column("topic_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("spaces", "topic_id")
