"""Задачи планировщика. Состояние — в БД, каждая задача идемпотентна (SPEC 10)."""

import asyncio
import gzip
import logging
import os
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash import i18n
from catcash.bot import formatting, keyboards, pipeline, replies, sending
from catcash.repositories import inbound as inbound_repo
from catcash.repositories import jobs as jobs_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import budgets, currency, events, llm_telemetry, reports, spaces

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
                t = i18n.get(space.language)
                text = formatting.month_summary(
                    result, t, tz=space.timezone, base_currency=space.base_currency
                )
                markup = None
                suggestion = await replies.suggestion_text(session, space, t, None)
                if suggestion is not None:  # шаблона нет, а трат достаточно (specs/v2 В12)
                    text += "\n\n" + suggestion
                    markup = keyboards.budget_suggestion(t)
                await session.commit()
            log.info("period closed", extra={"space_id": space_id})
            if chat_id is not None:
                await sending.send_to_thread(
                    bot, chat_id, spaces.thread_of(space), text,
                    reply_markup=markup, parse_mode=formatting.HTML,
                )  # fmt: skip
        except Exception:
            log.exception("period_roll failed", extra={"space_id": space_id})


async def daily_reminder(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], now: datetime | None = None
) -> None:
    """Вечернее напоминание (specs/v2 В13): местное время перешло reminder_time, а сегодня
    (по местной дате) записей нет. Ключ job_runs — space:{id}:{местная дата}."""
    async with sessionmaker() as session:
        space_ids = [s.id for s in await spaces_repo.list_active(session) if s.reminder_time]
    for space_id in space_ids:
        try:
            async with sessionmaker() as session:
                space = await spaces_repo.get(session, space_id)
                if space is None or space.status != "active" or space.reminder_time is None:
                    continue
                zone = ZoneInfo(space.timezone)
                local_now = (now or datetime.now(UTC)).astimezone(zone)
                if local_now.time() < space.reminder_time:
                    continue
                today = local_now.date()
                midnight = datetime(today.year, today.month, today.day, tzinfo=zone)
                if await transactions_repo.created_between(
                    session, space.id, midnight.astimezone(UTC), local_now.astimezone(UTC)
                ):
                    continue
                if not await jobs_repo.claim(
                    session, "daily_reminder", f"space:{space.id}:{today}"
                ):
                    continue
                chat_id = await spaces.chat_id_of(session, space)
                await events.track(session, "reminder_sent", space_id=space.id)
                await session.commit()
            if chat_id is not None:
                await sending.send_to_thread(
                    bot, chat_id, spaces.thread_of(space), i18n.get(space.language).REMINDER_TEXT
                )
            log.info("reminder sent", extra={"space_id": space_id})
        except Exception:
            log.exception("daily_reminder failed", extra={"space_id": space_id})


WEEKLY_HOUR = 10  # понедельник, 10:00–10:59 местного времени (SPEC 10)


async def weekly_report(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], now: datetime | None = None
) -> None:
    """Отчёт за прошедшие 7 дней и состояние бюджета; ключ job_runs — space:{id}:{понедельник}."""
    async with sessionmaker() as session:
        space_ids = [
            s.id for s in await spaces_repo.list_active(session) if s.weekly_report_enabled
        ]
    for space_id in space_ids:
        try:
            async with sessionmaker() as session:
                space = await spaces_repo.get(session, space_id)
                if space is None or not space.weekly_report_enabled:
                    continue
                local_now = (now or datetime.now(UTC)).astimezone(ZoneInfo(space.timezone))
                if local_now.weekday() != 0 or local_now.hour != WEEKLY_HOUR:
                    continue
                monday = local_now.date()
                if not await jobs_repo.claim(
                    session, "weekly_report", f"space:{space.id}:{monday}"
                ):
                    continue
                period = reports.days_period(
                    monday - timedelta(days=7), monday - timedelta(days=1), space.timezone
                )
                rep = await reports.build_report(session, space, period)
                t = i18n.get(space.language)
                text = (
                    formatting.report(
                        rep,
                        t,
                        base_currency=space.base_currency,
                        today=monday,
                        title=t.WEEK_TITLE,
                    )
                    + "\n\n"
                    + await replies.budget_text(session, space)
                )
                chat_id = await spaces.chat_id_of(session, space)
                await session.commit()
            if chat_id is not None:
                await sending.send_to_thread(
                    bot, chat_id, spaces.thread_of(space), text, parse_mode=formatting.HTML
                )
            log.info("weekly report sent", extra={"space_id": space_id})
        except Exception:
            log.exception("weekly_report failed", extra={"space_id": space_id})


BACKUP_NAME = re.compile(r"^catcash-(\d{8})\.sql\.gz$")


def _remove_old_backups(folder: Path, cutoff: date) -> None:
    for old in folder.iterdir():
        match = BACKUP_NAME.match(old.name)
        if match and datetime.strptime(match.group(1), "%Y%m%d").date() < cutoff:
            old.unlink()


async def backup(
    database_url: str, schema: str, backup_dir: str, keep_days: int, today: date | None = None
) -> Path | None:
    """pg_dump схемы бота | gzip → BACKUP_DIR/catcash-YYYYMMDD.sql.gz, старые удаляются."""
    today = today or datetime.now(UTC).date()
    url = make_url(database_url).set(drivername="postgresql")
    env = {**os.environ, "PGPASSWORD": url.password or ""}  # пароль — не в аргументах процесса
    dsn = url.set(password=None).render_as_string(hide_password=False)
    folder = Path(backup_dir)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    target = folder / f"catcash-{today:%Y%m%d}.sql.gz"
    partial = target.with_name(target.name + ".part")
    try:
        process = await asyncio.create_subprocess_exec(
            "pg_dump", "--dbname", dsn, "--schema", schema, "--no-owner",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
        )  # fmt: skip
        assert process.stdout is not None and process.stderr is not None
        with gzip.open(partial, "wb") as out:
            while chunk := await process.stdout.read(1 << 16):
                out.write(chunk)
        stderr = (await process.stderr.read()).decode(errors="replace")
        if await process.wait() != 0:
            raise RuntimeError(f"pg_dump exit {process.returncode}: {stderr[:300]}")
        partial.replace(target)
    except Exception:
        partial.unlink(missing_ok=True)
        log.exception("backup failed")
        return None
    await asyncio.to_thread(_remove_old_backups, folder, today - timedelta(days=keep_days))
    log.info("backup done", extra={"file": target.name, "bytes": target.stat().st_size})
    return target


async def llm_calls_cleanup(
    sessionmaker: async_sessionmaker[AsyncSession], keep_days: int, now: datetime | None = None
) -> int:
    """Удаляет телеметрию LLM-роутера старше LLM_TELEMETRY_KEEP_DAYS; повтор безвреден."""
    deleted = await llm_telemetry.cleanup(sessionmaker, keep_days, now or datetime.now(UTC))
    log.info("llm_calls cleanup done", extra={"deleted": deleted})
    return deleted
