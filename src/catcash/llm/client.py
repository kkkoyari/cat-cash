"""Обёртка над google-genai: семафор, таймаут, один немедленный повтор (SPEC 7.7)."""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol, TypeVar

from google import genai
from google.genai import types

log = logging.getLogger(__name__)


class LLMError(Exception):
    """Вызов не удался (таймаут, 429, 5xx, невалидный JSON) — сообщение уходит в pending."""


T = TypeVar("T")


@dataclass(frozen=True)
class LLMResponse[T]:
    value: T  # результат validate(data)
    data: dict[str, Any]  # сырой JSON модели — сохраняется в inbound_messages.llm_response
    model: str
    latency_ms: int


class LLMClient(Protocol):
    async def generate_json(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        validate: Callable[[dict[str, Any]], T],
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


class GeminiClient:
    def __init__(self, api_key: str, *, timeout_seconds: float, max_concurrency: int) -> None:
        self._client = genai.Client(api_key=api_key)
        self._timeout = timeout_seconds
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def _call_once(
        self, model: str, system: str, user_text: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            temperature=0,
        )
        response = await asyncio.wait_for(
            self._client.aio.models.generate_content(
                model=model, contents=user_text, config=config
            ),
            timeout=self._timeout,
        )
        return decode_json(response.text)

    async def generate_json(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        validate: Callable[[dict[str, Any]], T],
    ) -> LLMResponse[T]:
        last_error: Exception | None = None
        async with self._semaphore:
            for attempt in (1, 2):
                started = time.monotonic()
                try:
                    data = await self._call_once(model, system, user_text, schema)
                    value = validate(data)
                except Exception as exc:  # таймаут, ошибки API и разбора — всё повторяем
                    last_error = exc
                    log.warning(
                        "llm call failed",
                        extra={"attempt": attempt, "error": type(exc).__name__, "model": model},
                    )
                    continue
                latency = int((time.monotonic() - started) * 1000)
                return LLMResponse(value=value, data=data, model=model, latency_ms=latency)
        raise LLMError(type(last_error).__name__) from last_error
