"""Запись телеметрии LLM-роутера в llm_calls (specs/llm-fallback.md, 7.1).

Очередь в памяти и фоновая запись пачками в своей сессии, вне транзакции апдейта:
сбой записи теряет метрики, а не сообщения.
"""

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from catcash.llm.telemetry import CallEvent
from catcash.repositories import llm_calls as llm_calls_repo

log = logging.getLogger(__name__)

QUEUE_SIZE = 1000
BATCH_SIZE = 50
FLUSH_SECONDS = 5.0


class DbTelemetrySink:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        flush_seconds: float = FLUSH_SECONDS,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._flush_seconds = flush_seconds
        self._queue: asyncio.Queue[CallEvent] = asyncio.Queue(QUEUE_SIZE)
        self._task: asyncio.Task[None] | None = None
        self.dropped = 0

    def record(self, event: CallEvent) -> None:
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            self.dropped += 1
            if self.dropped % 100 == 1:
                log.warning("llm telemetry queue full", extra={"dropped": self.dropped})

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.flush()  # дописываем остаток очереди

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            await self.flush()

    async def flush(self) -> None:
        while not self._queue.empty():
            batch: list[CallEvent] = []
            while len(batch) < BATCH_SIZE and not self._queue.empty():
                batch.append(self._queue.get_nowait())
            try:
                async with self._sessionmaker() as session, session.begin():
                    await llm_calls_repo.insert_many(session, batch)
            except Exception:
                log.exception("llm telemetry write failed", extra={"events": len(batch)})


async def cleanup(
    sessionmaker: async_sessionmaker[AsyncSession], keep_days: int, now: datetime
) -> int:
    async with sessionmaker() as session, session.begin():
        return await llm_calls_repo.delete_older_than(session, now - timedelta(days=keep_days))
