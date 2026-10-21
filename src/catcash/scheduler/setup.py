from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot.pipeline import Deps
from catcash.scheduler import jobs


def create_scheduler(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], deps: Deps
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
    return scheduler
