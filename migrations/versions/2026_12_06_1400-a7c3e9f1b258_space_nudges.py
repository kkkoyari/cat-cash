"""space nudges: budget suggestion pause, evening reminder time

Revision ID: a7c3e9f1b258
Revises: f5b2d8e4a136
Create Date: 2026-12-06 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3e9f1b258"
down_revision: str | Sequence[str] | None = "f5b2d8e4a136"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # specs/v2 В12: «Не надо» под бюджетом по тратам — не предлагать 30 дней
    op.add_column("spaces", sa.Column("budget_suggest_declined_at", sa.DateTime(timezone=True)))
    # specs/v2 В13: вечернее напоминание, местное время; null — выключено
    op.add_column("spaces", sa.Column("reminder_time", sa.Time()))


def downgrade() -> None:
    op.drop_column("spaces", "reminder_time")
    op.drop_column("spaces", "budget_suggest_declined_at")
