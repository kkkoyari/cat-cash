"""Health & Latency Tracker: circuit breaker и latency по звеньям (specs/llm-fallback.md, 5).

Состояние — в памяти процесса, после рестарта все звенья закрыты (Redis не используем).
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from catcash.llm.providers.base import Outcome

State = Literal["closed", "open", "half_open"]

MAX_COOLDOWN = 3600.0
TIMEOUTS_TO_OPEN = 3
LATENCY_WINDOW = 50


@dataclass
class LinkHealth:
    state: State = "closed"
    open_until: float = 0.0
    cooldown: float = 0.0  # последний cooldown — удваивается после неудачной пробы
    timeouts: int = 0
    probing: bool = False
    calls: int = 0
    latencies: deque[int] = field(default_factory=lambda: deque(maxlen=LATENCY_WINDOW))

    def percentile(self, pct: float) -> int | None:
        if not self.latencies:
            return None
        ordered = sorted(self.latencies)
        return ordered[min(len(ordered) - 1, int(len(ordered) * pct))]


class HealthTracker:
    def __init__(
        self,
        *,
        rate_limit_cooldown: float,
        server_cooldown: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rate_limit_cooldown = rate_limit_cooldown
        self._server_cooldown = server_cooldown
        self._clock = clock
        self._links: dict[str, LinkHealth] = {}
        self.transitions: list[tuple[str, State]] = []  # для сводки в лог

    def get(self, key: str) -> LinkHealth:
        return self._links.setdefault(key, LinkHealth())

    def snapshot(self) -> dict[str, LinkHealth]:
        return dict(self._links)

    def available(self, key: str) -> bool:
        """Пропустит ли acquire вызов сейчас; состояние не меняет и пробу не занимает."""
        health = self.get(key)
        if health.state == "open":
            return self._clock() >= health.open_until
        return not health.probing

    def acquire(self, key: str) -> bool:
        """Можно ли вызывать звено сейчас; в half_open пропускается ровно один пробный вызов."""
        health = self.get(key)
        if health.state == "open":
            if self._clock() < health.open_until:
                return False
            self._set(key, health, "half_open")
        if health.state == "half_open":
            if health.probing:
                return False
            health.probing = True
        return True

    def record(
        self, key: str, outcome: Outcome, latency_ms: int | None, retry_after: float | None = None
    ) -> None:
        health = self.get(key)
        was_probe = health.probing
        health.probing = False
        health.calls += 1
        if outcome == "ok" and latency_ms is not None:
            health.latencies.append(latency_ms)

        base: float | None = None
        if outcome == "rate_limited":
            base = max(self._rate_limit_cooldown, retry_after or 0)
        elif outcome == "server_error":
            base = self._server_cooldown
        elif outcome == "timeout":
            health.timeouts += 1
            if was_probe or health.timeouts >= TIMEOUTS_TO_OPEN:
                base = self._server_cooldown

        if base is None:
            if outcome != "timeout":
                health.timeouts = 0
            if health.state != "closed" and outcome != "timeout":
                health.cooldown = 0.0
                self._set(key, health, "closed")
            return

        cooldown = min(MAX_COOLDOWN, max(base, health.cooldown * 2) if was_probe else base)
        health.cooldown = cooldown
        health.open_until = self._clock() + cooldown
        health.timeouts = 0
        self._set(key, health, "open")

    def _set(self, key: str, health: LinkHealth, state: State) -> None:
        if health.state != state:
            health.state = state
            self.transitions.append((key, state))
