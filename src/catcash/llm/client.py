"""Протокол LLM-клиента и общие типы. Реализация — роутер llm/router.py (specs/llm-fallback.md)."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol, TypeVar


class LLMError(Exception):
    """Вызов не удался (таймаут, 429, 5xx, невалидный JSON) — сообщение уходит в pending."""


T = TypeVar("T")

# Назначение вызова: по нему роутер выбирает цепочку моделей.
Purpose = Literal["parse", "correction", "split", "questions"]


@dataclass(frozen=True)
class Audio:
    """Голосовое сообщение: байты и MIME-тип (у Telegram — audio/ogg, Opus)."""

    data: bytes
    mime_type: str = "audio/ogg"


@dataclass(frozen=True)
class LLMResponse[T]:
    value: T  # результат validate(data)
    data: dict[str, Any]  # сырой JSON модели — сохраняется в inbound_messages.llm_response
    model: str  # «provider:model» звена, которое ответило
    latency_ms: int
    transcript_by: str | None = None  # звено расшифровки, если голосовое шло без Gemini


class LLMClient(Protocol):
    async def generate_json(
        self,
        *,
        purpose: Purpose,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        validate: Callable[[dict[str, Any]], T],
        audio: Audio | None = None,
    ) -> LLMResponse[T]:
        """validate бросает исключение, если ответ не проходит схему — это тоже сбой вызова."""
        ...


def decode_json(text: str | None) -> dict[str, Any]:
    if not text:
        raise LLMError("empty response")
    try:
        data = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise LLMError("invalid JSON") from exc
    if not isinstance(data, dict):
        raise LLMError("JSON is not an object")
    return data
