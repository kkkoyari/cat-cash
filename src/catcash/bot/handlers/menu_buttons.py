"""Кнопки нижнего меню в личке (SPEC 16): подпись кнопки — как команда.

Подписи узнаются на обоих языках: у пользователя может остаться клавиатура на прежнем языке.
"""

from aiogram import Bot, F, Router
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.bot.handlers import commands, lang
from catcash.bot.handlers import settings as settings_handlers
from catcash.db.models import Space, User
from catcash.i18n import Texts

ACTIONS = ("budget", "report", "last", "categories", "families", "settings", "language")


def _labels() -> dict[str, tuple[str, Texts]]:
    """Подпись кнопки → (действие, тексты языка этой подписи)."""
    labels: dict[str, tuple[str, Texts]] = {}
    for t in i18n.all_texts():
        for action in ACTIONS:
            labels[getattr(t, f"MENU_{action.upper()}")] = (action, t)
    return labels


LABELS = _labels()


async def on_menu_button(
    message: Message,
    session: AsyncSession,
    user: User,
    space: Space | None,
    bot: Bot,
    t: Texts,
) -> None:
    action, label_texts = LABELS[message.text or ""]
    match action:
        case "budget":
            await commands.cmd_budget(message, session, user, space, bot, t)
        case "report":
            await commands.show_report(message, session, space, t)
        case "last":
            await commands.cmd_last(message, session, space, t)
        case "categories":
            await settings_handlers.show_categories(message, session, space, t)
        case "families":
            await commands.cmd_family(message, session, user, t)
        case "settings":
            await settings_handlers.cmd_settings(message, session, space, t)
        case "language":
            # «🌐 English» на русской клавиатуре — сразу на английский, в одно нажатие
            target = i18n.other(label_texts.CODE)
            await lang.switch(bot, session, user, space, message.chat, target)


def create_router() -> Router:
    router = Router(name="menu_buttons")
    router.message.register(on_menu_button, F.chat.type == "private", F.text.in_(set(LABELS)))
    return router
