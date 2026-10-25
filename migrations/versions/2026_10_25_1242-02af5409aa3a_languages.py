"""languages

Revision ID: 02af5409aa3a
Revises: 49a6d1c489eb
Create Date: 2026-10-25 12:42:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "02af5409aa3a"
down_revision: str | Sequence[str] | None = "49a6d1c489eb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LANGUAGE_CHECK = "language IN ('ru','en')"

# Стартовые категории на момент миграции (SPEC 16): (kind, русское название, ключ).
# Своя копия, а не импорт из кода: миграция не должна меняться вместе с приложением.
DEFAULT_KEYS = [
    ("expense", "Продукты", "groceries"),
    ("expense", "Кафе и рестораны", "cafes"),
    ("expense", "Дом", "home"),
    ("expense", "Транспорт", "transport"),
    ("expense", "Здоровье", "health"),
    ("expense", "Развлечения", "entertainment"),
    ("expense", "Подписки", "subscriptions"),
    ("expense", "Подарки", "gifts"),
    ("expense", "Другое", "other"),
    ("income", "Зарплата", "salary"),
    ("income", "Подработка", "side_jobs"),
    ("income", "Возвраты", "refunds"),
    ("income", "Проценты и кэшбэк", "interest"),
    ("income", "Прочие доходы", "other_income"),
]


def upgrade() -> None:
    """Upgrade schema."""
    # Все, кто уже пользуется ботом, работают по-русски: у них русские категории.
    for table in ("users", "spaces"):
        op.add_column(
            table, sa.Column("language", sa.Text(), server_default=sa.text("'ru'"), nullable=False)
        )
        op.create_check_constraint(op.f(f"ck_{table}_language"), table, LANGUAGE_CHECK)
    # нижнее меню ещё никому не показано — бот пришлёт его один раз при следующем ответе в личке
    op.add_column("users", sa.Column("menu_language", sa.Text(), nullable=True))
    op.add_column("categories", sa.Column("default_key", sa.Text(), nullable=True))
    # Ключ — только у стартовых категорий с нетронутым названием; переименованные — свои.
    values = sa.values(
        sa.column("kind", sa.Text),
        sa.column("name", sa.Text),
        sa.column("key", sa.Text),
        name="defaults",
    ).data(DEFAULT_KEYS)
    categories = sa.table(
        "categories", sa.column("kind"), sa.column("name"), sa.column("default_key")
    )
    op.execute(
        categories.update()
        .where(categories.c.kind == values.c.kind, categories.c.name == values.c.name)
        .values(default_key=values.c.key)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("categories", "default_key")
    op.drop_column("users", "menu_language")
    for table in ("spaces", "users"):
        op.drop_constraint(op.f(f"ck_{table}_language"), table, type_="check")
        op.drop_column(table, "language")
