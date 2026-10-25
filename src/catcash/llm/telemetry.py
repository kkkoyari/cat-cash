"""События телеметрии роутера (specs/llm-fallback.md, 7). Без текста, сумм и ответа модели."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

from catcash.llm.providers.base import Outcome

Tier = Literal["fast", "smart", "questions", "transcribe", "shadow"]


@dataclass(frozen=True)
class CallEvent:
    call_id: uuid.UUID
    purpose: str
    tier: Tier
    provider: str
    model: str
    attempt: int
    outcome: Outcome
    repair: bool = False
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    error_code: str | None = None
    agreement: dict[str, bool] | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class TelemetrySink(Protocol):
    def record(self, event: CallEvent) -> None:
        """Не блокирует и не бросает: сбой телеметрии не должен ронять разбор."""
        ...


class NullSink:
    def record(self, event: CallEvent) -> None:
        pass


class MemorySink:
    """Для тестов: события в списке."""

    def __init__(self) -> None:
        self.events: list[CallEvent] = []

    def record(self, event: CallEvent) -> None:
        self.events.append(event)
