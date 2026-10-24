import re
from datetime import UTC, datetime
from typing import Any

from aiogram.filters import Filter
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import User
from catcash.repositories import pending_inputs
from catcash.services import topics

CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


class PendingInputFilter(Filter):
    """Бот ждёт текстовый ввод одного из этих видов (pending_inputs); кладёт его в `pending`."""

    def __init__(self, *kinds: str, reply_to_prompt: bool = False) -> None:
        self.kinds = kinds
        # Ввод засчитывается только ответом на сообщение-приглашение (payload.prompt_message_id):
        # остальные сообщения идут обычным путём и не портят настройки.
        self.reply_to_prompt = reply_to_prompt

    async def __call__(
        self, message: Message, session: AsyncSession, user: User
    ) -> bool | dict[str, Any]:
        pending = await pending_inputs.get_active(
            session, user.id, message.chat.id, datetime.now(UTC)
        )
        if pending is None or pending.kind not in self.kinds:
            return False
        if self.reply_to_prompt:
            reply = message.reply_to_message
            if reply is None or reply.message_id != pending.payload.get("prompt_message_id"):
                return False
        return {"pending": pending}


class TopicLinkFilter(Filter):
    """Сообщение в группе с топиками — ссылка на топик (SPEC 14.2); кладёт её в `link`."""

    async def __call__(self, message: Message) -> bool | dict[str, Any]:
        if not message.chat.is_forum or not message.text:
            return False
        link = topics.parse_link(message.text)
        return {"link": link} if link is not None else False
