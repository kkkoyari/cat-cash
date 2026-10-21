from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from catcash.bot import texts


async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP)


def create_router() -> Router:
    router = Router(name="commands")
    router.message.register(cmd_help, Command("help"))
    return router
