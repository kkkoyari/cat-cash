import logging

from aiogram import Bot, Dispatcher
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot import menu
from catcash.bot.handlers import (
    balance,
    budget_suggest,
    callbacks,
    card_edit,
    commands,
    edits,
    lang,
    membership,
    messages,
    start,
    topics,
)
from catcash.bot.handlers import settings as settings_handlers
from catcash.bot.middlewares import ContextMiddleware, DbSessionMiddleware, EventsMiddleware
from catcash.bot.pipeline import Deps
from catcash.config import Settings
from catcash.db.session import create_engine, create_sessionmaker
from catcash.llm.client import LLMClient
from catcash.llm.factory import build_router
from catcash.scheduler.setup import create_scheduler
from catcash.services.currency import OpenErApiProvider
from catcash.services.llm_telemetry import DbTelemetrySink

log = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "edited_message", "callback_query", "my_chat_member", "chat_member"]


def build_dispatcher(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, llm: LLMClient
) -> Dispatcher:
    dp = Dispatcher(settings=settings, deps=Deps.create(llm, settings))
    dp.update.outer_middleware(DbSessionMiddleware(sessionmaker))
    context = ContextMiddleware()
    for observer in (dp.message, dp.edited_message, dp.callback_query):
        observer.outer_middleware(context)
    usage = EventsMiddleware()  # команды и кнопки → events (specs/v2.md, В16)
    dp.message.middleware(usage)
    dp.callback_query.middleware(usage)
    # Порядок важен: membership ловит служебные сообщения миграции; topics — выбор топика
    # (ссылку на топик messages принял бы за запись); start — онбординг и ввод
    # через pending_inputs (как и settings); edits — reply на карточку раньше, чем messages
    # примет его за запись.
    dp.include_routers(
        membership.create_router(),
        topics.create_router(),
        start.create_router(),
        lang.create_router(),
        commands.create_router(),
        settings_handlers.create_router(),
        balance.create_router(),
        budget_suggest.create_router(),
        card_edit.create_router(),
        edits.create_router(),
        callbacks.create_router(),
        messages.create_router(),
    )
    return dp


def attach_scheduler(dp: Dispatcher, scheduler: AsyncIOScheduler) -> None:
    # Хуки обязательно async: синхронные aiogram запускает в отдельном потоке без event loop,
    # а AsyncIOScheduler.start() требует работающий loop.
    async def start_scheduler() -> None:
        scheduler.start()

    async def stop_scheduler() -> None:
        scheduler.shutdown(wait=False)

    dp.startup.register(start_scheduler)
    dp.shutdown.register(stop_scheduler)


async def run(settings: Settings) -> None:
    engine = create_engine(settings.database_url, settings.db_schema)
    sessionmaker = create_sessionmaker(engine)
    bot = Bot(settings.bot_token.get_secret_value())
    telemetry = DbTelemetrySink(sessionmaker)
    llm = build_router(settings, telemetry)
    dp = build_dispatcher(sessionmaker, settings, llm)
    scheduler = create_scheduler(
        bot,
        sessionmaker,
        Deps(llm=llm, settings=settings),  # llm_retry — без лимита: сообщения уже приняты
        OpenErApiProvider(settings.fx_api_url),
    )
    attach_scheduler(dp, scheduler)
    dp.startup.register(menu.setup_commands)  # меню «/» на двух языках (SPEC 16)

    async def start_telemetry() -> None:
        telemetry.start()

    async def stop_llm() -> None:
        await llm.aclose()
        await telemetry.stop()

    dp.startup.register(start_telemetry)
    dp.shutdown.register(stop_llm)
    log.info("starting polling")
    try:
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        await bot.session.close()
        await engine.dispose()
