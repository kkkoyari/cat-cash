"""Защита от спама: лишние сообщения отбрасываются до вызова LLM (журнал решений, этап 6).

Скользящее окно в памяти процесса: бот один, Redis не используем (SPEC 3); после рестарта
счётчики обнуляются — это не страшно.
"""

import time
from collections import deque
from enum import Enum


class Verdict(Enum):
    ALLOW = "allow"
    WARN = "warn"  # первое отброшенное сообщение в окне — предупредить
    DROP = "drop"  # остальные — молча


class RateLimiter:
    def __init__(self, max_messages: int, window_seconds: float) -> None:
        self.max_messages = max_messages
        self.window = window_seconds
        self._events: dict[int, deque[float]] = {}
        self._warned_until: dict[int, float] = {}

    def check(self, key: int, now: float | None = None) -> Verdict:
        """key — пользователь; лимит общий для всех его чатов с ботом."""
        if self.max_messages <= 0:
            return Verdict.ALLOW
        now = time.monotonic() if now is None else now
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - self.window:
            events.popleft()
        if len(events) < self.max_messages:
            events.append(now)
            return Verdict.ALLOW
        if self._warned_until.get(key, 0) > now:
            return Verdict.DROP
        self._warned_until[key] = events[0] + self.window  # до освобождения первого слота
        return Verdict.WARN
