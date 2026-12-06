"""Фейковый Bot для хендлер-тестов: запросы к Telegram записываются, а не отправляются."""

import itertools
import re
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageText, GetFile, SendMessage, TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberAdministrator,
    ChatMemberUpdated,
    File,
    Message,
    Update,
    User,
)

from catcash.i18n import en, ru

PROGRESS_TEXTS = {ru.PROGRESS, ru.PROGRESS_VOICE, en.PROGRESS, en.PROGRESS_VOICE}
BOT_USER = User(id=42, is_bot=True, first_name="CatCash", username="catcash_bot")  # id = токен
HTML_TAGS = {"b", "i", "u", "s", "code", "pre", "a", "blockquote", "tg-spoiler"}


class _TelegramHtml(HTMLParser):
    """Как Telegram разбирает parse_mode=HTML: только его теги, парные, «&» — только сущностью."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag not in HTML_TAGS:
            raise ValueError(f"unsupported tag {tag}")
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            raise ValueError(f"unexpected end tag {tag}")

    def handle_data(self, data: str) -> None:
        if "<" in data or ">" in data:
            raise ValueError("bare < or >")


def is_html(method: Any) -> bool:
    return getattr(method, "parse_mode", None) == "HTML"


def valid_html(text: str) -> bool:
    if re.search(r"&(?!(lt|gt|amp|quot);)", text):
        return False
    parser = _TelegramHtml()
    try:
        parser.feed(text)
        parser.close()
    except ValueError:
        return False
    return not parser.stack


def plain(method: Any) -> str:
    """Текст, как его видит человек: без HTML-тегов и сущностей."""
    return unescape(re.sub(r"</?[a-z-]+>", "", method.text)) if is_html(method) else method.text


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self._ids = itertools.count(1000)
        self.last_message_id = 0
        self.files: dict[str, bytes] = {}  # file_id → содержимое (голосовые)
        self.missing_threads: set[int] = set()  # топики, которых «нет» в группе
        self._sent_ids: dict[int, int] = {}  # id(SendMessage) → message_id

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None):  # noqa: ASYNC109
        if isinstance(method, SendMessage) and method.message_thread_id in self.missing_threads:
            raise TelegramBadRequest(method, "Bad Request: message thread not found")
        if isinstance(method, SendMessage | EditMessageText) and is_html(method):
            if not valid_html(method.text):
                raise TelegramBadRequest(method, "Bad Request: can't parse entities")
        self.requests.append(method)
        if isinstance(method, SendMessage | EditMessageText):
            chat_id = int(method.chat_id) if method.chat_id is not None else 0
            message_id = getattr(method, "message_id", None) or next(self._ids)
            self.last_message_id = message_id
            if isinstance(method, SendMessage):
                self._sent_ids[id(method)] = message_id
            return Message(
                message_id=message_id,
                date=datetime.now(UTC),
                chat=Chat(id=chat_id, type="private" if chat_id > 0 else "group"),
                from_user=BOT_USER,
                text=plain(method),
            )
        if isinstance(method, GetFile):
            return File(
                file_id=method.file_id, file_unique_id=method.file_id, file_path=method.file_id
            )
        return True

    async def stream_content(
        self, url: str, *args: Any, **kwargs: Any
    ) -> AsyncGenerator[bytes, None]:
        yield self.files[url.rsplit("/", 1)[-1]]

    async def close(self) -> None:
        pass

    def sent_texts(self) -> list[str]:
        """Тексты бота без «Записываю…»: оно потом правкой превращается в результат."""
        return [
            plain(r)
            for r in self.requests
            if isinstance(r, SendMessage | EditMessageText) and r.text not in PROGRESS_TEXTS
        ]

    def visible(self) -> list[SimpleNamespace]:
        """Отправленные (с момента очистки requests) сообщения бота в порядке отправки, с текстом
        после последней правки: «Записываю…» уже превратилось в карточку."""
        view: dict[int, SimpleNamespace] = {}
        for r in self.requests:
            if isinstance(r, SendMessage):
                message_id = self._sent_ids[id(r)]
                view[message_id] = SimpleNamespace(
                    message_id=message_id, chat_id=r.chat_id, text=plain(r),
                    message_thread_id=r.message_thread_id, reply_markup=r.reply_markup,
                )  # fmt: skip
            elif isinstance(r, EditMessageText) and r.message_id in view:
                view[r.message_id].text = plain(r)
                view[r.message_id].reply_markup = r.reply_markup
        return list(view.values())

    def of(self, method_type: type) -> list[Any]:
        return [r for r in self.requests if isinstance(r, method_type)]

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
        message_id: int | None = None,
        reply_to_bot: int | None = None,
        **fields: Any,
    ) -> Update:
        chat = chat or Chat(id=user.id, type="private", first_name=user.first_name)
        if reply_to_bot is not None:
            fields["reply_to_message"] = Message(
                message_id=reply_to_bot,
                date=datetime.now(UTC),
                chat=chat,
                from_user=BOT_USER,
                text="карточка",
            )
        msg = Message(
            message_id=message_id or next(self._message_ids),
            date=datetime.now(UTC),
            chat=chat,
            from_user=user,
            text=text,
            **fields,
        )
        return Update(update_id=next(self._update_ids), message=msg)

    def edited(self, user: User, message_id: int, text: str, *, chat: Chat | None = None) -> Update:
        chat = chat or Chat(id=user.id, type="private", first_name=user.first_name)
        msg = Message(
            message_id=message_id,
            date=datetime.now(UTC),
            edit_date=int(datetime.now(UTC).timestamp()),
            chat=chat,
            from_user=user,
            text=text,
        )
        return Update(update_id=next(self._update_ids), edited_message=msg)

    def callback(
        self,
        user: User,
        data: str,
        *,
        chat: Chat | None = None,
        message_id: int | None = None,
        **message_fields: Any,
    ) -> Update:
        """message_id — сообщение бота с кнопкой (по умолчанию новое)."""
        chat = chat or Chat(id=user.id, type="private", first_name=user.first_name)
        msg = Message(
            message_id=message_id or next(self._message_ids),
            date=datetime.now(UTC),
            chat=chat,
            from_user=BOT_USER,
            text="…",
            **message_fields,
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


class FakeLLM:
    """LLM-клиент с заранее заданными ответами: текст сообщения -> JSON модели."""

    def __init__(self) -> None:
        self.responses: dict[str, dict[str, Any]] = {}
        self.splits: dict[str, list[dict[str, Any]]] = {}
        self.failing = False
        self.calls: list[dict[str, Any]] = []

    def answer(self, text: str, **data: Any) -> None:
        base = {
            "amount": None, "currency": None, "category": None, "note": None, "date": None,
            "multiple_records": False, "query": None, "clarification": None,
        }  # fmt: skip
        self.responses[text] = base | data

    def answer_split(self, text: str, *records: dict[str, Any]) -> None:
        """Ответ агента-делителя на сообщение text; заодно первый вызов скажет «несколько»."""
        self.answer(text, intent="expense", multiple_records=True)
        base = {"amount": None, "currency": None, "category": None, "note": None, "date": None}
        self.splits[text] = [base | record for record in records]

    async def generate_json(self, *, purpose, system, user_text, schema, validate, audio=None):
        from catcash.llm.client import LLMError, LLMResponse

        if audio is not None:  # голосовое: ответ ищем по «содержимому» аудио
            user_text = "voice:" + audio.data.decode()
        call = {"purpose": purpose, "system": system, "text": user_text, "schema": schema}
        self.calls.append(call)
        is_split = "records" in schema["properties"]
        known = self.splits if is_split else self.responses
        if self.failing or user_text not in known:
            raise LLMError("fake failure")
        data = {"records": self.splits[user_text]} if is_split else self.responses[user_text]
        return LLMResponse(value=validate(data), data=data, model="fake:model", latency_ms=7)


class FakeRates:
    """Провайдер курсов: 1 USD = rate валюты."""

    source = "fake"

    def __init__(self, rate_date=None, rates=None) -> None:
        from datetime import date
        from decimal import Decimal

        self.rate_date = rate_date or date(2026, 10, 21)
        self.rates = rates or {
            "USD": Decimal(1), "RUB": Decimal("82.5"), "EUR": Decimal("0.89"),
            "GEL": Decimal("2.5"), "AMD": Decimal("380"), "KZT": Decimal("450"),
        }  # fmt: skip
        self.calls = 0

    async def fetch_latest(self):
        self.calls += 1
        return self.rate_date, dict(self.rates)
