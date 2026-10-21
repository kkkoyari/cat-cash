"""Задачи планировщика. Состояние — в БД, каждая задача идемпотентна (SPEC 10)."""

import logging
from datetime import UTC, datetime

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot import pipeline
from catcash.repositories import inbound as inbound_repo
from catcash.services import currency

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


async def fx_refresh(
    sessionmaker: async_sessionmaker[AsyncSession],
    provider: currency.RateProvider,
    only_if_missing: bool = False,
) -> None:
    """Загрузка курсов (SPEC 9, 10). Ошибка — в лог, повтор следующим запуском."""
    try:
        async with sessionmaker() as session:
            today = datetime.now(UTC).date()
            if only_if_missing and await currency.has_rates_for(session, today):
                return
            rate_date, count = await currency.refresh_rates(session, provider)
            await session.commit()
        log.info("fx rates refreshed", extra={"rate_date": str(rate_date), "count": count})
    except Exception:
        log.exception("fx_refresh failed")
