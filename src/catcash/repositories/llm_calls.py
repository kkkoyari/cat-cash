from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import LlmCall
from catcash.llm.telemetry import CallEvent


async def insert_many(session: AsyncSession, events: Sequence[CallEvent]) -> None:
    if not events:
        return
    rows = [
        {
            "created_at": e.created_at,
            "call_id": e.call_id,
            "purpose": e.purpose,
            "tier": e.tier,
            "provider": e.provider,
            "model": e.model,
            "attempt": e.attempt,
            "repair": e.repair,
            "outcome": e.outcome,
            "latency_ms": e.latency_ms,
            "prompt_tokens": e.prompt_tokens,
            "completion_tokens": e.completion_tokens,
            "error_code": e.error_code,
            "agreement": e.agreement,
        }
        for e in events
    ]
    await session.execute(insert(LlmCall), rows)


async def delete_older_than(session: AsyncSession, cutoff: datetime) -> int:
    result = await session.execute(delete(LlmCall).where(LlmCall.created_at < cutoff))
    return result.rowcount or 0
