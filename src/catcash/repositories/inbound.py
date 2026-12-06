from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import InboundMessage


async def insert_new(
    session: AsyncSession,
    *,
    space_id: int,
    user_id: int,
    chat_id: int,
    message_id: int,
    text: str,
    message_sent_at: datetime,
    input_kind: str = "text",
    voice_file_id: str | None = None,
    answers_inbound_id: int | None = None,
) -> InboundMessage | None:
    """INSERT ... ON CONFLICT (chat_id, message_id) DO NOTHING; None — повторная доставка."""
    stmt = (
        insert(InboundMessage)
        .values(
            space_id=space_id,
            user_id=user_id,
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            message_sent_at=message_sent_at,
            input_kind=input_kind,
            voice_file_id=voice_file_id,
            answers_inbound_id=answers_inbound_id,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=[InboundMessage.chat_id, InboundMessage.message_id])
        .returning(InboundMessage)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_message(
    session: AsyncSession, space_id: int, chat_id: int, message_id: int
) -> InboundMessage | None:
    stmt = select(InboundMessage).where(
        InboundMessage.space_id == space_id,
        InboundMessage.chat_id == chat_id,
        InboundMessage.message_id == message_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get(session: AsyncSession, space_id: int, inbound_id: int) -> InboundMessage | None:
    stmt = select(InboundMessage).where(
        InboundMessage.space_id == space_id, InboundMessage.id == inbound_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_clarification(
    session: AsyncSession, space_id: int, chat_id: int, bot_message_id: int
) -> InboundMessage | None:
    """Сообщение, на которое бот переспросил сообщением bot_message_id."""
    stmt = select(InboundMessage).where(
        InboundMessage.space_id == space_id,
        InboundMessage.chat_id == chat_id,
        InboundMessage.clarification_message_id == bot_message_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def last_by_user(
    session: AsyncSession, space_id: int, chat_id: int, user_id: int
) -> InboundMessage | None:
    """Последнее сообщение участника в чате (id сообщений в чате растут)."""
    stmt = (
        select(InboundMessage)
        .where(
            InboundMessage.space_id == space_id,
            InboundMessage.chat_id == chat_id,
            InboundMessage.user_id == user_id,
        )
        .order_by(InboundMessage.message_id.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def answers_of(session: AsyncSession, space_id: int, inbound_id: int) -> list[InboundMessage]:
    """Ответы на переспрос к сообщению inbound_id, по порядку."""
    stmt = (
        select(InboundMessage)
        .where(InboundMessage.space_id == space_id, InboundMessage.answers_inbound_id == inbound_id)
        .order_by(InboundMessage.id)
    )
    return list((await session.execute(stmt)).scalars())


async def update_fields(
    session: AsyncSession, space_id: int, inbound_id: int, **values: Any
) -> None:
    await session.execute(
        update(InboundMessage)
        .where(InboundMessage.space_id == space_id, InboundMessage.id == inbound_id)
        .values(updated_at=func.now(), **values)
        .execution_options(synchronize_session="fetch")
    )


async def list_pending_ids(session: AsyncSession, limit: int) -> list[int]:
    """Задача llm_retry: pending по всем спейсам; дальше каждая строка — со своим space_id."""
    stmt = (
        select(InboundMessage.id)
        .where(InboundMessage.status == "pending")
        .order_by(InboundMessage.id)
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def lock_pending(session: AsyncSession, inbound_id: int) -> InboundMessage | None:
    stmt = (
        select(InboundMessage)
        .where(InboundMessage.id == inbound_id, InboundMessage.status == "pending")
        .with_for_update(skip_locked=True)
    )
    return (await session.execute(stmt)).scalar_one_or_none()
