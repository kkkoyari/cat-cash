"""LLM-роутер: цепочки провайдеров, circuit breaker, repair, телеметрия, shadow.

Изолированный «сабагент» за протоколом LLMClient — specs/llm-fallback.md, разделы 4–8.
"""

import asyncio
import logging
import random
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, TypeVar

from pydantic import ValidationError

from catcash.llm.client import Audio, LLMError, LLMResponse, Purpose
from catcash.llm.health import HealthTracker
from catcash.llm.providers.base import Outcome, Provider, ProviderError
from catcash.llm.telemetry import CallEvent, NullSink, TelemetrySink, Tier

log = logging.getLogger(__name__)

T = TypeVar("T")

MAX_REPAIR_ERRORS = 5
SUMMARY_EVERY_SECONDS = 600
# Меньше секунды до конца бюджета — не вызываем: ответа не дождаться, а ложный таймаут
# засчитался бы звену и открыл его breaker.
MIN_ATTEMPT_SECONDS = 1.0
# Запасной путь голосового (specs 4.4): две попытки расшифровки по 5 с и 5 с на разбор текста.
# Это время закрыто для аудио-звеньев, пока расшифровка доступна.
TRANSCRIBE_ATTEMPTS = 2
TRANSCRIBE_TIMEOUT_SECONDS = 5.0
VOICE_RESERVE_SECONDS = 15.0
TRANSCRIBE_RETRY_ON = ("timeout", "server_error")
# Поля, по которым shadow сравнивается с основной моделью (specs 6).
SHADOW_FIELDS = ("intent", "amount", "currency", "category", "date", "multiple_records")
TRANSCRIBED_NOTE = (
    "\n\nГолосовое уже расшифровано: расшифровка — в сообщении пользователя. "
    "Перенеси её в transcript без изменений и разбери как обычный текст."
)


@dataclass(frozen=True)
class Link:
    """Звено цепочки: provider:model (у OpenRouter в имени модели бывает «:free»)."""

    provider: str
    model: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"

    @classmethod
    def parse(cls, value: str) -> "Link":
        provider, sep, model = value.strip().partition(":")
        if not sep or not provider or not model:
            raise ValueError(f"звено LLM должно быть вида provider:model, получено {value!r}")
        return cls(provider.lower(), model)


def parse_chain(value: str) -> list[Link]:
    return [Link.parse(part) for part in value.split(",") if part.strip()]


@dataclass(frozen=True)
class RouterConfig:
    fast: list[Link]
    smart: list[Link] = field(default_factory=list)
    questions: list[Link] = field(default_factory=list)  # пусто — fast
    transcribe: Link | None = None
    shadow: list[Link] = field(default_factory=list)
    shadow_sample_pct: float = 0
    timeout_seconds: float = 15
    max_attempts: int = 4
    call_budget_seconds: float = 30
    max_concurrency: int = 4


@dataclass
class _Call:
    call_id: uuid.UUID
    purpose: Purpose
    deadline: float
    attempts: int = 0
    repaired: bool = False
    reserve: float = 0.0  # секунды в конце бюджета, которые текущему этапу тратить нельзя


def _validation_errors(exc: Exception) -> list[str]:
    """«путь: тип» без значений из ответа модели (specs 4.2)."""
    if isinstance(exc, ValidationError):
        return [
            ".".join(str(p) for p in err["loc"]) + ": " + err["type"]
            for err in exc.errors()[:MAX_REPAIR_ERRORS]
        ]
    return [type(exc).__name__]


def repair_block(errors: list[str]) -> str:
    return (
        "\n\nПредыдущий ответ не прошёл проверку схемы: "
        + "; ".join(errors)
        + ".\nВерни JSON строго по схеме."
    )


def _dump(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return dict(value) if isinstance(value, dict) else {}


def _norm(name: str, value: Any) -> Any:
    if name == "multiple_records":
        return bool(value)
    if value is None:
        return None
    if name == "amount":
        try:
            return Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        except InvalidOperation:
            return value
    if name in ("currency", "category", "intent") and isinstance(value, str):
        return value.strip().lower() or None
    if isinstance(value, date):
        return value.isoformat()
    return value


def agreement(primary: Any, shadow: Any) -> dict[str, bool]:
    a, b = _dump(primary), _dump(shadow)
    return {name: _norm(name, a.get(name)) == _norm(name, b.get(name)) for name in SHADOW_FIELDS}


class LLMRouter:
    def __init__(
        self,
        config: RouterConfig,
        providers: dict[str, Provider],
        health: HealthTracker,
        sink: TelemetrySink | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._providers = providers
        self._health = health
        self._sink = sink or NullSink()
        self._clock = clock
        self._rand = rand
        self._config = config
        self._semaphore = asyncio.Semaphore(config.max_concurrency)
        self._shadow_semaphore = asyncio.Semaphore(1)
        self._shadow_tasks: set[asyncio.Task[None]] = set()
        self._last_summary = clock()

        skipped: set[str] = set()

        def usable(links: list[Link]) -> list[Link]:
            kept = [link for link in links if link.provider in providers]
            skipped.update(link.key for link in links if link.provider not in providers)
            return kept

        self.fast = usable(config.fast)
        self.smart = usable(config.smart)
        self.questions = usable(config.questions) if config.questions else self.fast
        self.shadow = usable(config.shadow)
        self.transcribe: Link | None = None
        if config.transcribe is not None:
            kept = usable([config.transcribe])
            if kept and hasattr(providers[kept[0].provider], "transcribe"):
                self.transcribe = kept[0]
        if skipped:
            log.warning("llm links skipped: no api key", extra={"links": sorted(skipped)})
        if not self.fast:
            log.error("llm fast chain is empty: every message will go to pending")

    def _supports_audio(self, link: Link) -> bool:
        return self._providers[link.provider].spec.supports_audio

    def _remaining(self, call: _Call) -> float:
        return call.deadline - call.reserve - self._clock()

    def _emit(self, call: _Call, tier: Tier, link: Link, attempt: int, outcome: Outcome, **kw):
        event = CallEvent(
            call_id=call.call_id,
            purpose=call.purpose,
            tier=tier,
            provider=link.provider,
            model=link.model,
            attempt=attempt,
            outcome=outcome,
            repair=kw.pop("repair", False),
            **kw,
        )
        try:
            self._sink.record(event)
        except Exception:  # телеметрия не должна ронять разбор
            log.exception("llm telemetry sink failed")
        level = logging.INFO if outcome in ("ok", "skipped_open") else logging.WARNING
        log.log(
            level,
            "llm call",
            extra={
                "call_id": str(call.call_id),
                "purpose": call.purpose,
                "tier": tier,
                "provider": link.provider,
                "model": link.model,
                "attempt": attempt,
                "outcome": outcome,
                "latency_ms": event.latency_ms,
                "error": event.error_code,
            },
        )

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
        call = _Call(uuid.uuid4(), purpose, self._clock() + self._config.call_budget_seconds)
        async with self._semaphore:
            try:
                response = await self._route(call, system, user_text, schema, validate, audio)
            finally:
                self._maybe_log_summary()
        if response is None:
            raise LLMError("all llm links failed")
        if purpose == "parse" and audio is None and response.transcript_by is None:
            self._maybe_shadow(call, system, user_text, schema, validate, response.value)
        return response

    async def _route(self, call, system, user_text, schema, validate, audio):
        if call.purpose == "questions":
            chain, tier = self.questions, "questions"
        else:
            chain, tier = self.fast, "fast"
        if audio is None:
            return await self._chain(call, chain, tier, system, user_text, schema, validate, None)

        audio_chain = [link for link in chain if self._supports_audio(link)]
        if self.transcribe is not None and self._health.available(self.transcribe.key):
            call.reserve = min(VOICE_RESERVE_SECONDS, self._config.call_budget_seconds / 2)
        response = await self._chain(
            call, audio_chain, tier, system, user_text, schema, validate, audio
        )
        call.reserve = 0.0
        if response is not None or self.transcribe is None:
            return response
        transcript = await self._transcribe(call, audio)
        if transcript is None:
            return None
        text_chain = [link for link in chain if not self._supports_audio(link)] or chain
        response = await self._chain(
            call, text_chain, tier, system + TRANSCRIBED_NOTE, transcript, schema, validate, None,
            inject={"transcript": transcript},
        )  # fmt: skip
        if response is None:
            return None
        return LLMResponse(
            value=response.value,
            data=response.data,
            model=response.model,
            latency_ms=response.latency_ms,
            transcript_by=self.transcribe.key,
        )

    async def _transcribe(self, call: _Call, audio: Audio) -> str | None:
        """До TRANSCRIBE_ATTEMPTS попыток; для breaker'а всё сообщение — один исход (последний)."""
        link = self.transcribe
        assert link is not None
        if self._remaining(call) < MIN_ATTEMPT_SECONDS:
            return None
        if not self._health.acquire(link.key):
            self._emit(call, "transcribe", link, 1, "skipped_open")
            return None
        provider: Any = self._providers[link.provider]
        attempt = 0
        while True:
            attempt += 1
            timeout = min(
                self._config.timeout_seconds, TRANSCRIBE_TIMEOUT_SECONDS, self._remaining(call)
            )
            started = self._clock()
            text: str | None = None
            outcome: Outcome = "ok"
            code: str | None = None
            retry_after: float | None = None
            try:
                text = await asyncio.wait_for(
                    provider.transcribe(model=link.model, audio=audio, timeout_s=timeout), timeout
                )
            except ProviderError as exc:
                outcome, code, retry_after = exc.outcome, exc.code, exc.retry_after
            except TimeoutError:
                outcome = "timeout"
            latency = int((self._clock() - started) * 1000)
            self._emit(
                call, "transcribe", link, attempt, outcome, latency_ms=latency, error_code=code
            )
            if (
                outcome not in TRANSCRIBE_RETRY_ON
                or attempt >= TRANSCRIBE_ATTEMPTS
                or self._remaining(call) < MIN_ATTEMPT_SECONDS
            ):
                self._health.record(link.key, outcome, latency, retry_after)
                return text

    async def _chain(
        self,
        call: _Call,
        links: list[Link],
        tier: Tier,
        system: str,
        user_text: str,
        schema: dict[str, Any],
        validate: Callable[[dict[str, Any]], T],
        audio: Audio | None,
        inject: dict[str, Any] | None = None,
    ) -> LLMResponse[T] | None:
        pending = list(links)
        current_system = system
        while pending:
            if (
                call.attempts >= self._config.max_attempts
                or self._remaining(call) < MIN_ATTEMPT_SECONDS
            ):
                return None
            link = pending.pop(0)
            key = link.key
            if not self._health.acquire(key):
                attempt = call.attempts + 1
                self._emit(call, tier, link, attempt, "skipped_open", repair=call.repaired)
                continue
            call.attempts += 1
            provider = self._providers[link.provider]
            timeout = min(self._config.timeout_seconds, self._remaining(call))
            started = self._clock()
            errors: list[str] = []
            retry_after: float | None = None
            code: str | None = None
            result = None
            value: Any = None
            try:
                result = await asyncio.wait_for(
                    provider.complete(
                        model=link.model,
                        system=current_system,
                        user_text=user_text,
                        schema=schema,
                        audio=audio,
                        timeout_s=timeout,
                    ),
                    timeout,
                )
                data = {**result.data, **inject} if inject else result.data
                value = validate(data)
                outcome: Outcome = "ok"
            except ProviderError as exc:
                outcome, code, retry_after = exc.outcome, exc.code or None, exc.retry_after
                if outcome == "invalid_json":
                    errors = ["ответ не является JSON-объектом"]
            except TimeoutError:
                outcome = "timeout"
            except Exception as exc:  # validate: ответ не прошёл Pydantic-схему
                outcome, errors = "schema_error", _validation_errors(exc)
                code = type(exc).__name__
            latency = int((self._clock() - started) * 1000)
            self._health.record(key, outcome, latency, retry_after)
            self._emit(
                call, tier, link, call.attempts, outcome,
                repair=call.repaired,
                latency_ms=latency,
                prompt_tokens=result.prompt_tokens if result else None,
                completion_tokens=result.completion_tokens if result else None,
                error_code=code,
            )  # fmt: skip
            if outcome == "ok":
                assert result is not None
                data = {**result.data, **inject} if inject else result.data
                return LLMResponse(value=value, data=data, model=key, latency_ms=latency)
            if errors and not call.repaired:
                call.repaired = True
                current_system = system + repair_block(errors)
                smart = [link for link in self.smart if audio is None or self._supports_audio(link)]
                if smart:
                    pending, tier = smart, "smart"
        return None

    def _maybe_shadow(self, call, system, user_text, schema, validate, primary_value) -> None:
        if not self.shadow or self._config.shadow_sample_pct <= 0:
            return
        if self._rand() * 100 >= self._config.shadow_sample_pct:
            return
        if self._shadow_semaphore.locked():
            return  # shadow занят — без очереди
        task = asyncio.create_task(
            self._shadow_run(call, system, user_text, schema, validate, primary_value)
        )
        self._shadow_tasks.add(task)
        task.add_done_callback(self._shadow_tasks.discard)

    async def _shadow_run(self, call, system, user_text, schema, validate, primary_value) -> None:
        async with self._shadow_semaphore:
            for attempt, link in enumerate(self.shadow, start=1):
                key = "shadow:" + link.key
                if not self._health.acquire(key):
                    self._emit(call, "shadow", link, attempt, "skipped_open")
                    continue
                started = self._clock()
                code: str | None = None
                retry_after: float | None = None
                result = None
                agree: dict[str, bool] | None = None
                try:
                    result = await asyncio.wait_for(
                        self._providers[link.provider].complete(
                            model=link.model, system=system, user_text=user_text,
                            schema=schema, audio=None, timeout_s=self._config.timeout_seconds,
                        ),
                        self._config.timeout_seconds,
                    )  # fmt: skip
                    agree = agreement(primary_value, validate(result.data))
                    outcome: Outcome = "ok"
                except ProviderError as exc:
                    outcome, code, retry_after = exc.outcome, exc.code or None, exc.retry_after
                except TimeoutError:
                    outcome = "timeout"
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    outcome, code = "schema_error", type(exc).__name__
                latency = int((self._clock() - started) * 1000)
                self._health.record(key, outcome, latency, retry_after)
                self._emit(
                    call, "shadow", link, attempt, outcome,
                    latency_ms=latency,
                    prompt_tokens=result.prompt_tokens if result else None,
                    completion_tokens=result.completion_tokens if result else None,
                    error_code=code,
                    agreement=agree,
                )  # fmt: skip

    def _maybe_log_summary(self) -> None:
        now = self._clock()
        if now - self._last_summary < SUMMARY_EVERY_SECONDS or not self._health.transitions:
            return
        self._last_summary = now
        self._health.transitions.clear()
        links = {
            key: {
                "state": h.state,
                "calls": h.calls,
                "p50_ms": h.percentile(0.5),
                "p95_ms": h.percentile(0.95),
            }
            for key, h in self._health.snapshot().items()
        }
        log.info("llm health", extra={"links": links})

    async def wait_shadow(self) -> None:
        """Для тестов: дождаться фоновых shadow-задач."""
        if self._shadow_tasks:
            await asyncio.gather(*list(self._shadow_tasks), return_exceptions=True)

    async def aclose(self) -> None:
        for task in list(self._shadow_tasks):
            task.cancel()
        await asyncio.gather(*list(self._shadow_tasks), return_exceptions=True)
        for provider in self._providers.values():
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()
