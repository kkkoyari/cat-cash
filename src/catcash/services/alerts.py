"""Алерты по лимитам категорий (SPEC 8.7)."""

import math
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import Category, Space
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.services import budgets


@dataclass(frozen=True)
class Alert:
    category: Category
    threshold: int  # наибольший из впервые достигнутых порогов
    budget: Decimal
    spent: Decimal
    pct: int
    suggestion: Decimal  # сумма для подсказки «+N категория»
    extra_balance: Decimal


def suggestion(budget: Decimal, spent: Decimal) -> Decimal:
    """Сколько предложить добавить: перерасход или 10 % бюджета, вверх до круглого числа."""
    step = 1000 if budget >= 10000 else 100
    need = max(spent - budget, budget / 10)
    return Decimal(math.ceil(need / step) * step)


async def check(
    session: AsyncSession, space: Space, category_id: int, moment: datetime
) -> Alert | None:
    """Проверяет пороги категории в периоде, куда попадает moment; новые пороги записывает.

    Порог срабатывает один раз за период на категорию; если после правки процент снова ниже
    порога, событие не удаляется. Если достигнуто сразу несколько порогов — одно сообщение
    про наибольший.
    """
    period = await budgets_repo.find_period_covering(session, space.id, moment)
    if period is None:
        return None
    budget, spent = await budgets.category_status(session, space, period, category_id)
    if budget <= 0:
        return None
    pct = spent / budget * 100
    thresholds = await budgets_repo.list_alert_thresholds(session, space.id)
    sent = await budgets_repo.sent_alert_thresholds(session, space.id, period.id, category_id)
    new = [t for t in thresholds if pct >= t and t not in sent]
    if not new:
        return None
    await budgets_repo.record_alert_events(session, period.id, category_id, new)
    category = await categories_repo.get(session, space.id, category_id)
    assert category is not None
    return Alert(
        category=category,
        threshold=max(new),
        budget=budget,
        spent=spent,
        pct=int(pct),
        suggestion=suggestion(budget, spent),
        extra_balance=await budgets.extra_balance(session, space.id),
    )
