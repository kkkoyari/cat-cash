from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import PendingInput


async def put(
    session: AsyncSession,
    *,
    user_id: int,
    chat_id: int,
    space_id: int,
    kind: str,
    expires_at: datetime,
    payload: dict[str, Any] | None = None,
) -> None:
    values = {
        "kind": kind,
        "space_id": space_id,
        "payload": payload or {},
        "expires_at": expires_at,
    }
    stmt = (
        insert(PendingInput)
        .values(user_id=user_id, chat_id=chat_id, **values)
        .on_conflict_do_update(
            index_elements=[PendingInput.user_id, PendingInput.chat_id], set_=values
        )
    )
    await session.execute(stmt)


async def get_active(
    session: AsyncSession, user_id: int, chat_id: int, now: datetime
) -> PendingInput | None:
    stmt = select(PendingInput).where(
        PendingInput.user_id == user_id,
        PendingInput.chat_id == chat_id,
        PendingInput.expires_at > now,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def remove(session: AsyncSession, user_id: int, chat_id: int) -> None:
    await session.execute(
        delete(PendingInput).where(PendingInput.user_id == user_id, PendingInput.chat_id == chat_id)
    )
