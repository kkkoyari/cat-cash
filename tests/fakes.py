"""Фейковый Bot для хендлер-тестов: запросы к Telegram записываются, а не отправляются."""

import itertools
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, SendMessage, TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberAdministrator,
    ChatMemberUpdated,
    Message,
    Update,
    User,
)

BOT_USER = User(id=4242, is_bot=True, first_name="CatCash", username="catcash_bot")


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self._ids = itertools.count(1000)

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None):  # noqa: ASYNC109
        self.requests.append(method)
        if isinstance(method, SendMessage | EditMessageText):
            chat_id = int(method.chat_id) if method.chat_id is not None else 0
            return Message(
                message_id=getattr(method, "message_id", None) or next(self._ids),
                date=datetime.now(UTC),
                chat=Chat(id=chat_id, type="private" if chat_id > 0 else "group"),
                from_user=BOT_USER,
                text=method.text,
            )
        return True

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    async def close(self) -> None:
        pass

    def sent_texts(self) -> list[str]:
        return [r.text for r in self.requests if isinstance(r, SendMessage | EditMessageText)]

    def last_markup(self) -> Any:
        sends = [r for r in self.requests if isinstance(r, SendMessage | EditMessageText)]
        return sends[-1].reply_markup if sends else None


def make_bot() -> Bot:
    return Bot("42:TEST", session=FakeSession())


def _member(status: str) -> dict[str, Any]:
    member: dict[str, Any] = {"status": status, "user": BOT_USER}
    if status == "kicked":
        member["until_date"] = 0
    if status == "administrator":
        # у администратора все права обязательны — заполняем их False
        for name, field in ChatMemberAdministrator.model_fields.items():
            if field.is_required() and name not in member:
                member[name] = False
    return member


class UpdateFactory:
    def __init__(self) -> None:
        self._update_ids = itertools.count(1)
        self._message_ids = itertools.count(1)

    def message(
        self,
        user: User,
        text: str | None = None,
        *,
        chat: Chat | None = None,
        **fields: Any,
    ) -> Update:
        chat = chat or Chat(id=user.id, type="private", first_name=user.first_name)
        msg = Message(
            message_id=next(self._message_ids),
            date=datetime.now(UTC),
            chat=chat,
            from_user=user,
            text=text,
            **fields,
        )
        return Update(update_id=next(self._update_ids), message=msg)

    def callback(self, user: User, data: str, *, chat: Chat | None = None) -> Update:
        chat = chat or Chat(id=user.id, type="private", first_name=user.first_name)
        msg = Message(
            message_id=next(self._message_ids),
            date=datetime.now(UTC),
            chat=chat,
            from_user=BOT_USER,
            text="…",
        )
        query = CallbackQuery(
            id=str(next(self._update_ids)),
            from_user=user,
            chat_instance="ci",
            data=data,
            message=msg,
        )
        return Update(update_id=next(self._update_ids), callback_query=query)

    def my_chat_member(self, by: User, chat: Chat, old_status: str, new_status: str) -> Update:
        event = ChatMemberUpdated.model_validate(
            {
                "chat": chat,
                "from": by,
                "date": datetime.now(UTC),
                "old_chat_member": _member(old_status),
                "new_chat_member": _member(new_status),
            }
        )
        return Update(update_id=next(self._update_ids), my_chat_member=event)
