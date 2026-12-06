"""Отправка алертов по лимитам в чат спейса (SPEC 8.7)."""

from datetime import datetime

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.bot import formatting, sending
from catcash.db.models import Space
from catcash.services import alerts as alerts_service


async def notify_alert(
    bot: Bot,
    session: AsyncSession,
    space: Space,
    chat_id: int | None,
    category_id: int,
    moment: datetime,
) -> None:
    """Алерт 80/100 % по категории (SPEC 8.7) — в чат спейса, один раз за период."""
    alert = await alerts_service.check(session, space, category_id, moment)
    if alert is None or chat_id is None:
        return
    await sending.send(
        bot,
        space,
        chat_id,
        formatting.alert(
            sending.texts(space),
            category=alert.category,
            threshold=alert.threshold,
            budget=alert.budget,
            spent=alert.spent,
            pct=alert.pct,
            suggestion=alert.suggestion,
            balance=alert.balance,
            base_currency=space.base_currency,
            forecast=alert.forecast,
        ),
        parse_mode=formatting.HTML,
    )
