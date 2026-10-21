"""Миграции и приложение работают в отдельной схеме (общий Postgres на сервере, SPEC 11)."""

import asyncio
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import pool, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from catcash.db.models import Space
from catcash.db.session import create_engine, create_sessionmaker
from catcash.services import context, spaces
from catcash.services.spaces import SpaceDefaults
from tests.conftest import ROOT, TEST_DATABASE_URL

SCHEMA = "catcash_schema_test"


async def _execute(*statements: str) -> None:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=pool.NullPool)
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))
    await engine.dispose()


def _alembic(schema: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    cfg.attributes["configure_logger"] = False
    cfg.attributes["db_schema"] = schema
    return cfg


@pytest.fixture
def schema(migrated_db):
    asyncio.run(_execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE", f"CREATE SCHEMA {SCHEMA}"))
    yield SCHEMA
    asyncio.run(_execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))


def test_migrations_go_into_configured_schema(schema):
    command.upgrade(_alembic(schema), "head")

    async def tables() -> set[str]:
        engine = create_async_engine(TEST_DATABASE_URL, poolclass=pool.NullPool)
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": schema},
            )
            result = {r[0] for r in rows}
        await engine.dispose()
        return result

    assert {"alembic_version", "users", "spaces", "transactions"} <= asyncio.run(tables())


def test_missing_schema_fails_fast(migrated_db):
    with pytest.raises(RuntimeError, match="не найдена"):
        command.upgrade(_alembic("catcash_no_such_schema"), "head")


async def test_app_engine_uses_schema(schema):
    await asyncio.to_thread(command.upgrade, _alembic(schema), "head")
    engine = create_engine(TEST_DATABASE_URL, schema)
    async with create_sessionmaker(engine)() as session:
        user = await context.upsert_user(
            session, context.TelegramUser(1, "Герман", None, "ru"), SpaceDefaults("RUB", "UTC")
        )
        await spaces.ensure_personal_space(
            session, user, SpaceDefaults("RUB", "UTC"), datetime.now(UTC)
        )
        await session.commit()
        assert await session.scalar(select(Space.id)) is not None
    await engine.dispose()

    count = create_async_engine(TEST_DATABASE_URL, poolclass=pool.NullPool)
    async with count.connect() as conn:
        in_schema = await conn.scalar(text(f"SELECT count(*) FROM {schema}.spaces"))
        in_public = await conn.scalar(text("SELECT count(*) FROM public.spaces"))
    await count.dispose()
    assert (in_schema, in_public) == (1, 0)
