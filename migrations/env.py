import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from catcash.config import DatabaseSettings
from catcash.db import models  # noqa: F401  — регистрирует таблицы в metadata
from catcash.db.base import Base
from catcash.db.session import connect_args

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database() -> tuple[str, str]:
    """(url, схема). Тесты передают их через config; иначе — DATABASE_URL и DB_SCHEMA из .env."""
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url, config.attributes.get("db_schema", "public")
    settings = DatabaseSettings()  # type: ignore[call-arg]
    return settings.database_url, settings.db_schema


def run_migrations_offline() -> None:
    url, schema = _database()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.execute(f'SET search_path TO "{schema}"')
        context.run_migrations()


def do_run_migrations(connection: Connection, schema: str) -> None:
    exists = connection.execute(
        text("SELECT 1 FROM pg_namespace WHERE nspname = :schema"), {"schema": schema}
    ).scalar()
    connection.commit()  # закрыть autobegin, иначе Alembic не закоммитит миграцию
    if not exists:
        raise RuntimeError(f"Схема {schema!r} не найдена: создайте её и выдайте права (SPEC 11)")
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # Схему создаёт администратор БД (SPEC 11); таблицы и alembic_version попадают в неё
    # через search_path.
    url, schema = _database()
    engine = create_async_engine(url, poolclass=pool.NullPool, connect_args=connect_args(schema))
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations, schema)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
