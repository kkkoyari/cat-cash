"""Продуктовая аналитика (specs/v2.md, В16).

Событие пишется в той же транзакции, что и действие: откат действия откатывает и событие.
В props — только короткие служебные значения (шаг, команда, префикс кнопки), никогда текст
сообщений, суммы и имена.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.repositories import events as events_repo

Prop = str | int | bool | None


async def track(
    session: AsyncSession,
    name: str,
    *,
    user_id: int | None = None,
    space_id: int | None = None,
    **props: Prop,
) -> None:
    await events_repo.add(session, name=name, user_id=user_id, space_id=space_id, props=props)


async def happened(session: AsyncSession, name: str, space_id: int) -> bool:
    return await events_repo.happened(session, name, space_id)
