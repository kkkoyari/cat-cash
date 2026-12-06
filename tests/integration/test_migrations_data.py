"""Миграции на базе с данными, а не на пустой.

Пустая база не ловит ошибки переноса данных: так миграция 11b91e8a1fe7 упала на проде, где
уже были доходы. Здесь схема накатывается по одной ревизии поверх данных, заведённых на
первой ревизии, затем откатывается до первой ревизии и накатывается снова.

Миграции, меняющие данные, должны проходить этот тест; если новая миграция трогает таблицу,
которой нет в SEED, — дополните SEED.
"""

import asyncio

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import make_url

from tests.conftest import ROOT, TEST_DATABASE_URL

SCHEMA = "catcash_migrations_data_test"

# Данные в схеме первой ревизии: всё, что есть у живого бота. id генерируются по порядку с 1.
SEED = [
    "INSERT INTO users (telegram_user_id, first_name, timezone) VALUES "
    "(111, 'Герман', 'Europe/Moscow'), (222, 'Вика', 'Asia/Tbilisi')",
    "INSERT INTO spaces (type, name, telegram_chat_id, owner_user_id, base_currency, timezone) "
    "VALUES ('personal', 'Личный', NULL, 1, 'RUB', 'Europe/Moscow'), "
    "('family', 'Семья', -500, 1, 'RUB', 'Europe/Moscow')",
    "UPDATE users SET personal_space_id = 1 WHERE id = 1",
    "INSERT INTO space_members (space_id, user_id, role, input_currency) VALUES "
    "(1, 1, 'owner', NULL), (2, 1, 'owner', 'GEL'), (2, 2, 'member', NULL)",
    "INSERT INTO categories (space_id, name, emoji, sort_order, is_default, is_archived) VALUES "
    "(1, 'Продукты', '🛒', 0, false, false), (1, 'Другое', '📦', 8, true, false), "
    "(2, 'Продукты', '🛒', 0, false, false), (2, 'Другое', '📦', 8, true, false), "
    "(2, 'Старое', '🗄', 9, false, true), (2, 'Спорт', '⚽', 10, false, false)",
    "INSERT INTO alert_rules (space_id, threshold_pct) VALUES (1, 80), (1, 100), (2, 80)",
    "INSERT INTO budget_defaults (space_id, category_id, amount) VALUES (1, 1, 40000)",
    "INSERT INTO budget_periods (space_id, period_start, period_end, status, leftover_snapshot, "
    "closed_at) VALUES "
    "(1, '2026-08-31 21:00+00', '2026-09-30 21:00+00', 'closed', 1500, '2026-09-30 21:05+00'), "
    "(1, '2026-09-30 21:00+00', '2026-10-31 21:00+00', 'open', NULL, NULL), "
    "(2, '2026-09-30 21:00+00', '2026-10-31 21:00+00', 'open', NULL, NULL)",
    "INSERT INTO budget_limits (budget_period_id, category_id, amount) VALUES "
    "(1, 1, 40000), (2, 1, 40000)",
    "INSERT INTO inbound_messages (space_id, user_id, chat_id, message_id, text, "
    "message_sent_at, status, result_kind, attempts, model, llm_response, latency_ms) VALUES "
    "(1, 1, 111, 1, 'такси 1200', '2026-10-20 09:00+00', 'parsed', 'transaction', 0, "
    "'m', '{\"intent\": \"expense\"}', 900), "
    "(1, 1, 111, 2, '+50000', '2026-10-20 10:00+00', 'parsed', 'transaction', 0, 'm', NULL, 800), "
    "(2, 2, -500, 3, 'кофе', '2026-10-20 11:00+00', 'pending', NULL, 2, NULL, NULL, NULL)",
    # расходы с категорией и доходы без неё — как было до категорий доходов
    "INSERT INTO transactions (space_id, user_id, inbound_message_id, type, category_id, "
    "original_amount, original_currency, exchange_rate, base_amount, rate_date, note, raw_text, "
    "spent_at, message_sent_at, source_chat_id, source_message_id, bot_message_id, deleted_at) "
    "VALUES "
    "(1, 1, 1, 'EXPENSE', 1, 1200, 'RUB', 1, 1200, '2026-10-20', 'такси', 'такси 1200', "
    "'2026-10-20 09:00+00', '2026-10-20 09:00+00', 111, 1, 1001, NULL), "
    "(1, 1, 2, 'INCOME', NULL, 50000, 'RUB', 1, 50000, '2026-10-20', 'зарплата', '+50000', "
    "'2026-10-20 10:00+00', '2026-10-20 10:00+00', 111, 2, 1002, NULL), "
    "(2, 2, NULL, 'INCOME', NULL, 100, 'USD', 82.5, 8250, '2026-10-19', NULL, '+100$', "
    "'2026-10-19 10:00+00', '2026-10-19 10:00+00', -500, 4, 1003, '2026-10-19 12:00+00'), "
    "(2, 2, NULL, 'EXPENSE', 3, 50, 'GEL', 33, 1650, '2026-10-19', 'хинкали', '50 лари', "
    "'2026-10-19 11:00+00', '2026-10-19 11:00+00', -500, 5, 1004, NULL)",
    "INSERT INTO budget_allocations (space_id, budget_period_id, category_id, user_id, "
    "original_amount, original_currency, exchange_rate, base_amount, raw_text, source_chat_id, "
    "source_message_id, bot_message_id) VALUES "
    "(1, 2, 1, 1, 2000, 'RUB', 1, 2000, '+2000 продукты', 111, 6, 1005)",
    "INSERT INTO alert_events (budget_period_id, category_id, threshold_pct) VALUES (2, 1, 80)",
    "INSERT INTO currency_rates (base, quote, rate, rate_date, source) VALUES "
    "('USD', 'RUB', 82.5, '2026-10-19', 'test'), ('USD', 'GEL', 2.5, '2026-10-19', 'test')",
    "INSERT INTO job_runs (job, key) VALUES ('period_close', 'space:1:2026-08-31')",
    "INSERT INTO pending_inputs (user_id, chat_id, kind, space_id, payload, expires_at) VALUES "
    "(1, 111, 'budget_template', 1, '{\"prompt_message_id\": 7}', '2026-10-20 10:10+00')",
]

TABLES = (
    "users", "spaces", "space_members", "alert_rules", "budget_defaults", "budget_periods",
    "budget_limits", "inbound_messages", "transactions", "budget_allocations", "alert_events",
    "currency_rates", "job_runs", "pending_inputs",
)  # fmt: skip


async def _sql(*statements: str, fetch: str | None = None, schema: str = SCHEMA) -> list:
    url = make_url(TEST_DATABASE_URL)
    conn = await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database=url.database,
        server_settings={"search_path": schema},
    )
    try:
        async with conn.transaction():
            for statement in statements:
                await conn.execute(statement)
        return [tuple(row) for row in await conn.fetch(fetch)] if fetch else []
    finally:
        await conn.close()


def sql(*statements: str, fetch: str | None = None) -> list:
    return asyncio.run(_sql(*statements, fetch=fetch))


def counts() -> dict[str, int]:
    query = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM {t}" for t in TABLES)
    return dict(sql(fetch=query))


@pytest.fixture
def alembic_cfg(migrated_db):
    """Отдельная схема, чтобы не трогать общую тестовую базу и её схему public."""
    asyncio.run(
        _sql(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE", f"CREATE SCHEMA {SCHEMA}", schema="public")
    )
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    cfg.attributes["configure_logger"] = False
    cfg.attributes["db_schema"] = SCHEMA
    yield cfg
    asyncio.run(_sql(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE", schema="public"))


def revisions(cfg: Config) -> list[str]:
    """Ревизии от первой до головы, по порядку."""
    return [r.revision for r in reversed(list(ScriptDirectory.from_config(cfg).walk_revisions()))]


def test_migrations_on_database_with_data(alembic_cfg):
    first, *rest = revisions(alembic_cfg)
    command.upgrade(alembic_cfg, first)
    sql(*SEED)
    seeded = counts()
    assert all(seeded.values()), seeded  # в каждой таблице есть строки

    for revision in rest:  # по одной: падение покажет, какая миграция сломалась
        command.upgrade(alembic_cfg, revision)
        assert counts() == seeded, f"после {revision} изменилось число строк"

    # смысл данных на голове: доходы — в доходных категориях, расходы — на месте
    rows = sql(
        fetch="SELECT t.id, t.type, c.name, c.kind, c.space_id = t.space_id "
        "FROM transactions t JOIN categories c ON c.id = t.category_id ORDER BY t.id"
    )
    assert rows == [
        (1, "EXPENSE", "Продукты", "expense", True),
        (2, "INCOME", "Прочие доходы", "income", True),
        (3, "INCOME", "Прочие доходы", "income", True),  # удалённые доходы — тоже
        (4, "EXPENSE", "Продукты", "expense", True),
    ]
    income = sql(
        fetch="SELECT space_id, count(*), count(*) FILTER (WHERE is_default) "
        "FROM categories WHERE kind = 'income' GROUP BY 1 ORDER BY 1"
    )
    assert income == [(1, 5, 1), (2, 5, 1)]
    # рабочий топик (SPEC 14.2): у существующих спейсов не выбран
    assert sql(fetch="SELECT id, topic_id FROM spaces ORDER BY id") == [(1, None), (2, None)]
    # языки (SPEC 16): у всех, кто уже есть, — русский; ключи — у стартовых категорий,
    # у своих («Старое») ключа нет
    assert sql(fetch="SELECT DISTINCT language FROM users UNION SELECT language FROM spaces") == [
        ("ru",)
    ]
    keys = sql(
        fetch="SELECT space_id, name, default_key FROM categories "
        "WHERE kind = 'expense' AND sort_order < 50 ORDER BY space_id, sort_order"
    )  # каталог (sort_order с 50) — ниже
    assert keys == [
        (1, "Продукты", "groceries"),
        (1, "Другое", "other"),
        (2, "Продукты", "groceries"),
        (2, "Другое", "other"),
        (2, "Старое", None),
        (2, "Спорт", None),
    ]
    income_keys = sql(
        fetch="SELECT DISTINCT default_key FROM categories WHERE kind = 'income' ORDER BY 1"
    )
    assert income_keys == [
        ("interest",), ("other_income",), ("refunds",), ("salary",), ("side_jobs",)
    ]  # fmt: skip
    # фонды накоплений (specs/v2 В5): у каждого спейса три стартовых, «Инвестиции» по умолчанию
    funds = sql(
        fetch="SELECT space_id, count(*), count(*) FILTER (WHERE is_default AND "
        "default_key = 'investments') FROM categories WHERE kind = 'savings' GROUP BY 1 ORDER BY 1"
    )
    assert funds == [(1, 3, 1), (2, 3, 1)]
    # каталог (specs/v2 В9): 20 скрытых расходных категорий у каждого спейса, без предложений;
    # в семье своя «Спорт» уже есть — каталожная пропущена
    catalog = sql(
        fetch="SELECT space_id, count(*), bool_and(is_archived), "
        "count(suggest_declined_at) FROM categories WHERE default_key IN ('pets', 'kids', "
        "'education', 'clothes', 'beauty', 'sport', 'travel', 'telecom', 'utilities', 'rent', "
        "'car', 'electronics', 'hobby', 'charity', 'taxes', 'loans', 'alcohol', 'tobacco', "
        "'insurance', 'courses') GROUP BY 1 ORDER BY 1"
    )
    assert catalog == [(1, 20, True, 0), (2, 19, True, 0)]

    # откат до первой ревизии и повторный накат на тех же данных
    for revision in reversed([first, *rest][:-1]):
        command.downgrade(alembic_cfg, revision)
        assert counts() == seeded, f"откат до {revision} потерял строки"
    command.upgrade(alembic_cfg, "head")
    assert counts() == seeded
