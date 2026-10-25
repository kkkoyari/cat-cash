"""Телеметрия LLM-роутера в llm_calls (specs/llm-fallback.md, 7)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from catcash.db.models import LlmCall
from catcash.llm.telemetry import CallEvent
from catcash.scheduler import jobs
from catcash.services.llm_telemetry import DbTelemetrySink


def _event(**kw) -> CallEvent:
    base = {
        "call_id": uuid.uuid4(),
        "purpose": "parse",
        "tier": "fast",
        "provider": "groq",
        "model": "llama",
        "attempt": 1,
        "outcome": "ok",
        "latency_ms": 320,
    }
    return CallEvent(**(base | kw))


async def test_sink_writes_batches(sessionmaker):
    sink = DbTelemetrySink(sessionmaker)
    call_id = uuid.uuid4()
    for attempt in range(1, 121):  # больше одной пачки
        sink.record(_event(call_id=call_id, attempt=attempt))
    sink.record(
        _event(tier="shadow", agreement={"intent": True, "amount": False}, prompt_tokens=90)
    )
    await sink.flush()
    async with sessionmaker() as session:
        rows = (await session.execute(select(LlmCall).order_by(LlmCall.id))).scalars().all()
    assert len(rows) == 121
    assert rows[0].call_id == call_id and rows[0].latency_ms == 320 and rows[0].repair is False
    assert rows[-1].agreement == {"intent": True, "amount": False}
    assert rows[-1].prompt_tokens == 90


async def test_sink_start_stop_flushes(sessionmaker):
    sink = DbTelemetrySink(sessionmaker, flush_seconds=3600)
    sink.start()
    sink.record(_event())
    await sink.stop()
    async with sessionmaker() as session:
        assert len((await session.execute(select(LlmCall))).scalars().all()) == 1


async def test_cleanup_removes_old_rows(sessionmaker):
    now = datetime(2026, 10, 25, 3, 30, tzinfo=UTC)
    sink = DbTelemetrySink(sessionmaker)
    sink.record(_event(created_at=now - timedelta(days=31)))
    sink.record(_event(created_at=now - timedelta(days=29)))
    await sink.flush()
    assert await jobs.llm_calls_cleanup(sessionmaker, 30, now) == 1
    assert await jobs.llm_calls_cleanup(sessionmaker, 30, now) == 0  # повтор безвреден
    async with sessionmaker() as session:
        assert len((await session.execute(select(LlmCall))).scalars().all()) == 1
