from datetime import UTC, datetime

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot.pipeline import Deps
from catcash.scheduler import jobs
from catcash.services.currency import RateProvider


def create_scheduler(
    bot: Bot,
    sessionmaker: async_sessionmaker[AsyncSession],
    deps: Deps,
    rate_provider: RateProvider,
) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(
        timezone="UTC",
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600},
    )
    scheduler.add_job(
        jobs.llm_retry,
        "interval",
        minutes=5,
        id="llm_retry",
        kwargs={"bot": bot, "sessionmaker": sessionmaker, "deps": deps},
    )
    scheduler.add_job(
        jobs.period_roll,
        "cron",
        minute=5,
        id="period_roll",
        kwargs={"bot": bot, "sessionmaker": sessionmaker},
    )
    scheduler.add_job(
        jobs.daily_reminder,
        "cron",
        minute="*/15",
        id="daily_reminder",
        kwargs={"bot": bot, "sessionmaker": sessionmaker},
    )
    scheduler.add_job(
        jobs.weekly_report,
        "cron",
        minute=0,
        id="weekly_report",
        kwargs={"bot": bot, "sessionmaker": sessionmaker},
    )
    scheduler.add_job(
        jobs.backup,
        "cron",
        hour=3,
        minute=0,
        id="backup",
        kwargs={
            "database_url": deps.settings.database_url,
            "schema": deps.settings.db_schema,
            "backup_dir": deps.settings.backup_dir,
            "keep_days": deps.settings.backup_keep_days,
        },
    )
    scheduler.add_job(
        jobs.llm_calls_cleanup,
        "cron",
        hour=3,
        minute=30,
        id="llm_calls_cleanup",
        kwargs={"sessionmaker": sessionmaker, "keep_days": deps.settings.llm_telemetry_keep_days},
    )
    fx_kwargs = {"sessionmaker": sessionmaker, "provider": rate_provider}
    scheduler.add_job(jobs.fx_refresh, "cron", hour=0, minute=15, id="fx_refresh", kwargs=fx_kwargs)
    # При старте — если курсов за сегодня (UTC) ещё нет.
    scheduler.add_job(
        jobs.fx_refresh,
        "date",
        run_date=datetime.now(UTC),
        id="fx_refresh_startup",
        kwargs=fx_kwargs | {"only_if_missing": True},
    )
    return scheduler
