"""Память спейса: подсказки по заметкам и алиасы валют (specs/v2.md В8)."""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import CurrencyAlias, SpaceHint

MAX_HINTS = 200


async def upsert_hint(
    session: AsyncSession, space_id: int, key: str, type_: str, category_id: int | None
) -> None:
    stmt = insert(SpaceHint).values(space_id=space_id, key=key, type=type_, category_id=category_id)
    stmt = stmt.on_conflict_do_update(
        index_elements=[SpaceHint.space_id, SpaceHint.key],
        set_={
            "type": type_,
            "category_id": category_id,
            "hits": SpaceHint.hits + 1,
            "updated_at": func.now(),
        },
    )
    await session.execute(stmt)


async def list_hints(session: AsyncSession, space_id: int) -> list[SpaceHint]:
    stmt = (
        select(SpaceHint)
        .where(SpaceHint.space_id == space_id)
        .order_by(SpaceHint.updated_at.desc())
        .limit(MAX_HINTS)
    )
    return list((await session.execute(stmt)).scalars())


async def upsert_alias(session: AsyncSession, space_id: int, from_code: str, to_code: str) -> None:
    stmt = insert(CurrencyAlias).values(space_id=space_id, from_code=from_code, to_code=to_code)
    stmt = stmt.on_conflict_do_update(
        index_elements=[CurrencyAlias.space_id, CurrencyAlias.from_code],
        set_={"to_code": to_code, "updated_at": func.now()},
    )
    await session.execute(stmt)


async def delete_alias(session: AsyncSession, space_id: int, from_code: str) -> None:
    stmt = CurrencyAlias.__table__.delete().where(
        CurrencyAlias.space_id == space_id, CurrencyAlias.from_code == from_code
    )
    await session.execute(stmt)


async def aliases(session: AsyncSession, space_id: int) -> dict[str, str]:
    stmt = select(CurrencyAlias.from_code, CurrencyAlias.to_code).where(
        CurrencyAlias.space_id == space_id
    )
    return {a.strip(): b.strip() for a, b in (await session.execute(stmt)).all()}
