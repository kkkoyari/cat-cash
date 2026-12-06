from typing import Any

from sqlalchemy import exists, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Event


async def add(
    session: AsyncSession,
    *,
    name: str,
    user_id: int | None,
    space_id: int | None,
    props: dict[str, Any],
) -> None:
    await session.execute(
        insert(Event).values(name=name, user_id=user_id, space_id=space_id, props=props)
    )


async def happened(session: AsyncSession, name: str, space_id: int) -> bool:
    stmt = select(exists().where(Event.name == name, Event.space_id == space_id))
    return bool((await session.execute(stmt)).scalar())
