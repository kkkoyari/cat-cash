"""Задачи планировщика. Состояние — в БД, каждая задача идемпотентна (SPEC 10)."""

import logging
from datetime import UTC, datetime

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot import formatting, pipeline
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import spaces as spaces_repo
from catcash.services import budgets, currency, spaces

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


async def period_roll(bot: Bot, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    """Закрытие истёкших периодов и итог месяца (SPEC 10). Каждый спейс — в своей транзакции.

    Идемпотентность — job_runs; сообщение отправляется после коммита, чтобы повтор задачи
    не прислал итог дважды.
    """
    async with sessionmaker() as session:
        space_ids = [space.id for space in await spaces_repo.list_active(session)]
    for space_id in space_ids:
        try:
            async with sessionmaker() as session:
                space = await spaces_repo.get(session, space_id)
                if space is None or space.status != "active":
                    continue
                result = await budgets.roll_period(session, space, datetime.now(UTC))
                if result is None:
                    continue
                chat_id = await spaces.chat_id_of(session, space)
                text = formatting.month_summary(
                    result, tz=space.timezone, base_currency=space.base_currency
                )
                await session.commit()
            log.info("period closed", extra={"space_id": space_id})
            if chat_id is not None:
                await bot.send_message(chat_id, text)
        except Exception:
            log.exception("period_roll failed", extra={"space_id": space_id})
