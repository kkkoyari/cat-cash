import re
from datetime import UTC, datetime
from typing import Any

from aiogram.filters import Filter
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import User
from catcash.repositories import pending_inputs

CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


class PendingInputFilter(Filter):
    """Бот ждёт текстовый ввод одного из этих видов (pending_inputs); кладёт его в `pending`."""

    def __init__(self, *kinds: str) -> None:
        self.kinds = kinds

    async def __call__(
        self, message: Message, session: AsyncSession, user: User
    ) -> bool | dict[str, Any]:
        pending = await pending_inputs.get_active(
            session, user.id, message.chat.id, datetime.now(UTC)
        )
        if pending is None or pending.kind not in self.kinds:
            return False
        return {"pending": pending}
