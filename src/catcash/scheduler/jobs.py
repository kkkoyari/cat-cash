"""Задачи планировщика. Состояние — в БД, каждая задача идемпотентна (SPEC 10)."""

import logging

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot import pipeline
from catcash.repositories import inbound as inbound_repo

log = logging.getLogger(__name__)

RETRY_BATCH = 20


async def llm_retry(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], deps: pipeline.Deps
) -> None:
    """Доразбор inbound_messages в статусе pending (SPEC 7.7). Каждое — в своей транзакции."""
    async with sessionmaker() as session:
        ids = await inbound_repo.list_pending_ids(session, RETRY_BATCH)
    for inbound_id in ids:
        try:
            async with sessionmaker() as session:
                inbound = await inbound_repo.lock_pending(session, inbound_id)
                if inbound is None:
                    continue
                await pipeline.retry_inbound(bot, session, deps, inbound)
                await session.commit()
        except Exception:
            log.exception("llm_retry failed", extra={"inbound_id": inbound_id})
