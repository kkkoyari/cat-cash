"""Общие типы адаптеров провайдеров (specs/llm-fallback.md, раздел 2)."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from catcash.llm.client import Audio

# Исход одного вызова провайдера (specs/llm-fallback.md, разделы 2 и 5).
Outcome = Literal[
    "ok",
    "timeout",
    "rate_limited",
    "server_error",
    "client_error",
    "invalid_json",
    "schema_error",
    "skipped_open",
]
JsonMode = Literal["json_schema", "json_object"]


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: Literal["gemini", "openai_compat"]
    api_key_env: str  # имя поля Settings с ключом
    base_url: str | None = None
    json_mode: JsonMode = "json_schema"
    supports_audio: bool = False


@dataclass(frozen=True)
class ProviderResult:
    data: dict[str, Any]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class ProviderError(Exception):
    """Сбой вызова, уже переведённый в Outcome; code — «429 RESOURCE_EXHAUSTED» для логов."""

    def __init__(self, outcome: Outcome, code: str = "", retry_after: float | None = None):
        super().__init__(f"{outcome} {code}".strip())
        self.outcome = outcome
        self.code = code
        self.retry_after = retry_after


class Provider(Protocol):
    spec: ProviderSpec

    async def complete(
        self,
        *,
        model: str,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        audio: Audio | None,
        timeout_s: float,
    ) -> ProviderResult:
        """Бросает ProviderError; JSON уже разобран (decode_json), но не провалидирован."""
        ...


class Transcriber(Protocol):
    async def transcribe(self, *, model: str, audio: Audio, timeout_s: float) -> str: ...


def outcome_for_status(status: int) -> Outcome:
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "server_error"
    return "client_error"
