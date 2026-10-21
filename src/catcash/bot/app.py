import logging

from aiogram import Bot, Dispatcher
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.bot.handlers import commands, membership, start
from catcash.bot.middlewares import ContextMiddleware, DbSessionMiddleware
from catcash.config import Settings
from catcash.db.session import create_engine, create_sessionmaker

log = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "edited_message", "callback_query", "my_chat_member", "chat_member"]


def build_dispatcher(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> Dispatcher:
    dp = Dispatcher(settings=settings)
    dp.update.outer_middleware(DbSessionMiddleware(sessionmaker))
    context = ContextMiddleware()
    for observer in (dp.message, dp.edited_message, dp.callback_query):
        observer.outer_middleware(context)
    # Порядок важен: membership ловит служебные сообщения миграции,
    # start — онбординг и ввод через pending_inputs раньше обычных команд.
    dp.include_routers(membership.create_router(), start.create_router(), commands.create_router())
    return dp


async def run(settings: Settings) -> None:
    engine = create_engine(settings.database_url, settings.db_schema)
    bot = Bot(settings.bot_token.get_secret_value())
    dp = build_dispatcher(create_sessionmaker(engine), settings)
    log.info("starting polling")
    try:
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        await bot.session.close()
        await engine.dispose()
