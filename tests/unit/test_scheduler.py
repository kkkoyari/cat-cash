import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from catcash.bot.app import attach_scheduler, build_dispatcher
from catcash.bot.pipeline import Deps
from catcash.config import Settings
from catcash.scheduler.setup import create_scheduler
from tests.fakes import FakeLLM, FakeRates, make_bot


async def test_scheduler_starts_and_stops_with_dispatcher():
    # БД не нужна: engine не подключается, пока к нему не обратились
    sessionmaker = async_sessionmaker(create_async_engine("postgresql+asyncpg://localhost/unused"))
    settings = Settings(bot_token="42:TEST", database_url="unused")
    llm = FakeLLM()
    bot = make_bot()
    dp = build_dispatcher(sessionmaker, settings, llm)
    scheduler = create_scheduler(bot, sessionmaker, Deps(llm, settings), FakeRates())
    attach_scheduler(dp, scheduler)

    await dp.emit_startup(bot=bot)
    assert scheduler.running
    assert {job.id for job in scheduler.get_jobs()} >= {"llm_retry", "fx_refresh"}
    await dp.emit_shutdown(bot=bot)
    await asyncio.sleep(0)  # AsyncIOScheduler останавливается через call_soon_threadsafe
    assert not scheduler.running
