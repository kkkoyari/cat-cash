import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import make_url, pool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from catcash.db.base import Base

ROOT = Path(__file__).resolve().parent.parent
# Порядок: переменная окружения → .env → локальный Postgres.
TEST_DATABASE_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or dotenv_values(ROOT / ".env").get("TEST_DATABASE_URL")
    or "postgresql+asyncpg://localhost/catcash_test"
)


async def _reset_schema() -> None:
    # Схема public пересоздаётся целиком — только в отдельной тестовой базе.
    if not make_url(TEST_DATABASE_URL).database.endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL должен указывать на базу с суффиксом _test")
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=pool.NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


@pytest.fixture(scope="session")
def migrated_db() -> str:
    """Чистая схема, накатанная миграциями Alembic (заодно проверяет миграции)."""
    asyncio.run(_reset_schema())
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
async def shared_engine(migrated_db: str) -> AsyncIterator[AsyncEngine]:
    # Один пул на весь прогон: база может быть за SSH-туннелем, где подключение стоит ~0,5 с.
    engine = create_async_engine(migrated_db, pool_size=5, max_overflow=5)
    yield engine
    await engine.dispose()


@pytest.fixture
async def engine(shared_engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield shared_engine
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with shared_engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as session:
        yield session
