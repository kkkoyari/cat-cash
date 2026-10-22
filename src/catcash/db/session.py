from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def connect_args(schema: str) -> dict[str, Any]:
    """Все таблицы бота живут в его схеме: search_path задаётся на уровне соединения asyncpg."""
    return {"server_settings": {"search_path": schema}}


def create_engine(database_url: str, schema: str = "public") -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_size=5,
        max_overflow=0,
        pool_pre_ping=True,
        connect_args=connect_args(schema),
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
