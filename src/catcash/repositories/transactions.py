from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import case, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import BudgetAllocation, Transaction


async def space_has_records(session: AsyncSession, space_id: int) -> bool:
    """Есть ли в спейсе хоть одна транзакция или добавка (в т.ч. удалённая)."""
    stmt = select(
        or_(
            exists().where(Transaction.space_id == space_id),
            exists().where(BudgetAllocation.space_id == space_id),
        )
    )
    return bool((await session.execute(stmt)).scalar())


async def space_has_entries(session: AsyncSession, space_id: int) -> bool:
    """Записал ли кто-то в спейсе хоть что-то сам: поправка баланса (сверка) не считается."""
    stmt = select(
        or_(
            exists().where(Transaction.space_id == space_id, Transaction.type != "ADJUSTMENT"),
            exists().where(BudgetAllocation.space_id == space_id),
        )
    )
    return bool((await session.execute(stmt)).scalar())


async def created_between(
    session: AsyncSession, space_id: int, start: datetime, end: datetime
) -> bool:
    """Записывали ли что-нибудь в спейсе в [start, end) (specs/v2 В13)."""
    stmt = select(
        exists().where(
            Transaction.space_id == space_id,
            Transaction.deleted_at.is_(None),
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
    )
    return bool((await session.execute(stmt)).scalar())


async def expense_stats(session: AsyncSession, space_id: int) -> tuple[datetime | None, int]:
    """Время первого расхода спейса и число расходов (specs/v2 В12)."""
    stmt = select(func.min(Transaction.spent_at), func.count()).where(
        Transaction.space_id == space_id,
        Transaction.type == "EXPENSE",
        Transaction.deleted_at.is_(None),
    )
    first, count = (await session.execute(stmt)).one()
    return first, int(count)


async def create(session: AsyncSession, **values: Any) -> Transaction:
    tx = Transaction(**values)
    session.add(tx)
    await session.flush()
    await session.refresh(tx)
    return tx


async def get(session: AsyncSession, space_id: int, tx_id: int) -> Transaction | None:
    stmt = select(Transaction).where(Transaction.space_id == space_id, Transaction.id == tx_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_bot_message(
    session: AsyncSession, space_id: int, chat_id: int, bot_message_id: int
) -> Transaction | None:
    stmt = select(Transaction).where(
        Transaction.space_id == space_id,
        Transaction.source_chat_id == chat_id,
        Transaction.bot_message_id == bot_message_id,
        Transaction.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_by_source(
    session: AsyncSession, space_id: int, chat_id: int, message_id: int
) -> list[Transaction]:
    """Живые записи из одного исходного сообщения (их несколько, если сработал делитель)."""
    stmt = (
        select(Transaction)
        .where(
            Transaction.space_id == space_id,
            Transaction.source_chat_id == chat_id,
            Transaction.source_message_id == message_id,
            Transaction.deleted_at.is_(None),
        )
        .order_by(Transaction.id)
    )
    return list((await session.execute(stmt)).scalars())


async def update_fields(session: AsyncSession, space_id: int, tx_id: int, **values: Any) -> None:
    await session.execute(
        update(Transaction)
        .where(Transaction.space_id == space_id, Transaction.id == tx_id)
        .values(updated_at=func.now(), **values)
        .execution_options(synchronize_session="fetch")
    )


# знак записи в балансе (specs/v2 В4): доход +, расход −, остальные — по direction
BALANCE_SIGN = case(
    (Transaction.type == "INCOME", 1),
    (Transaction.type == "EXPENSE", -1),
    (Transaction.direction == "in", 1),
    else_=-1,
)


async def balance(session: AsyncSession, space_id: int) -> Any:
    """Σ знак × base_amount по всем живым записям спейса за всё время."""
    stmt = select(func.coalesce(func.sum(BALANCE_SIGN * Transaction.base_amount), 0)).where(
        Transaction.space_id == space_id,
        Transaction.deleted_at.is_(None),
    )
    return (await session.execute(stmt)).scalar_one()


async def sum_expenses_between(
    session: AsyncSession, space_id: int, start: datetime, end: datetime
) -> Any:
    stmt = select(func.coalesce(func.sum(Transaction.base_amount), 0)).where(
        Transaction.space_id == space_id,
        Transaction.type == "EXPENSE",
        Transaction.deleted_at.is_(None),
        Transaction.spent_at >= start,
        Transaction.spent_at < end,
    )
    return (await session.execute(stmt)).scalar_one()


async def list_all(session: AsyncSession, space_id: int) -> list[Transaction]:
    """Все транзакции спейса, включая удалённые — для пересчёта при смене базовой валюты."""
    stmt = select(Transaction).where(Transaction.space_id == space_id).order_by(Transaction.id)
    return list((await session.execute(stmt)).scalars())


async def count_live(session: AsyncSession, space_id: int) -> int:
    stmt = select(func.count()).where(
        Transaction.space_id == space_id, Transaction.deleted_at.is_(None)
    )
    return (await session.execute(stmt)).scalar_one()


async def spent_by_category(
    session: AsyncSession, space_id: int, start: datetime, end: datetime
) -> dict[int, Any]:
    stmt = (
        select(Transaction.category_id, func.sum(Transaction.base_amount))
        .where(
            Transaction.space_id == space_id,
            Transaction.type == "EXPENSE",
            Transaction.deleted_at.is_(None),
            Transaction.spent_at >= start,
            Transaction.spent_at < end,
        )
        .group_by(Transaction.category_id)
    )
    return {c: a for c, a in (await session.execute(stmt)).all()}


@dataclass(frozen=True)
class Filters:
    """Фильтры вопросов и отчётов; все запросы — в пределах одного space_id."""

    start: datetime | None = None
    end: datetime | None = None
    type: str | None = None
    category_id: int | None = None
    user_id: int | None = None
    text: str | None = None


def _where(space_id: int, f: Filters) -> list[Any]:
    conditions: list[Any] = [Transaction.space_id == space_id, Transaction.deleted_at.is_(None)]
    if f.start is not None:
        conditions.append(Transaction.spent_at >= f.start)
    if f.end is not None:
        conditions.append(Transaction.spent_at < f.end)
    if f.type is not None:
        conditions.append(Transaction.type == f.type)
    if f.category_id is not None:
        conditions.append(Transaction.category_id == f.category_id)
    if f.user_id is not None:
        conditions.append(Transaction.user_id == f.user_id)
    if f.text:
        escaped = f.text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(or_(Transaction.note.ilike(pattern), Transaction.raw_text.ilike(pattern)))
    return conditions


async def aggregate(session: AsyncSession, space_id: int, f: Filters) -> tuple[Any, int]:
    """(сумма base_amount, количество) по фильтрам."""
    stmt = select(func.coalesce(func.sum(Transaction.base_amount), 0), func.count()).where(
        *_where(space_id, f)
    )
    total, count = (await session.execute(stmt)).one()
    return total, count


async def search(session: AsyncSession, space_id: int, f: Filters, limit: int) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(*_where(space_id, f))
        .order_by(Transaction.spent_at.desc(), Transaction.id.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def totals_by(
    session: AsyncSession, space_id: int, f: Filters, column: str
) -> dict[Any, Any]:
    """Сумма по category_id или user_id."""
    key = getattr(Transaction, column)
    stmt = select(key, func.sum(Transaction.base_amount)).where(*_where(space_id, f)).group_by(key)
    return {k: v for k, v in (await session.execute(stmt)).all()}


async def latest(session: AsyncSession, space_id: int, limit: int) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(Transaction.space_id == space_id, Transaction.deleted_at.is_(None))
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def for_export(session: AsyncSession, space_id: int, f: Filters) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(*_where(space_id, f))
        .order_by(Transaction.spent_at, Transaction.id)
    )
    return list((await session.execute(stmt)).scalars())


# --- накопления и долги (specs/v2 В5, В6) ---

# out — в фонд (+ фонд), in — из фонда (− фонд)
_FUND_SIGN = case((Transaction.direction == "out", 1), else_=-1)


async def fund_balances(
    session: AsyncSession, space_id: int, exclude_id: int | None = None
) -> dict[int, Any]:
    """Остаток каждого фонда: Σ out − Σ in по категории, в базовой валюте."""
    conditions = [
        Transaction.space_id == space_id,
        Transaction.type == "SAVING",
        Transaction.deleted_at.is_(None),
    ]
    if exclude_id is not None:
        conditions.append(Transaction.id != exclude_id)
    stmt = (
        select(Transaction.category_id, func.sum(_FUND_SIGN * Transaction.base_amount))
        .where(*conditions)
        .group_by(Transaction.category_id)
    )
    return {k: v for k, v in (await session.execute(stmt)).all()}


@dataclass(frozen=True)
class Debt:
    counterparty: str  # как написано в последней записи
    currency: str
    owed: Any  # > 0 — должны мне, < 0 — должен я


async def debts(session: AsyncSession, space_id: int) -> list[Debt]:
    """По каждому контрагенту (без учёта регистра) и валюте записи: Σ out − Σ in в original."""
    key = func.lower(Transaction.counterparty)
    sign = case((Transaction.direction == "out", 1), else_=-1)
    stmt = (
        select(
            func.max(Transaction.counterparty),
            Transaction.original_currency,
            func.sum(sign * Transaction.original_amount),
        )
        .where(
            Transaction.space_id == space_id,
            Transaction.type == "DEBT",
            Transaction.deleted_at.is_(None),
        )
        .group_by(key, Transaction.original_currency)
        .order_by(func.max(Transaction.spent_at).desc())
    )
    return [Debt(name, code.strip(), owed) for name, code, owed in await session.execute(stmt)]


async def counterparties(session: AsyncSession, space_id: int, limit: int = 30) -> list[str]:
    """Известные имена должников и кредиторов — в промпт, чтобы «Сане» и «Саня» совпали."""
    stmt = (
        select(func.max(Transaction.counterparty))
        .where(
            Transaction.space_id == space_id,
            Transaction.type == "DEBT",
            Transaction.deleted_at.is_(None),
        )
        .group_by(func.lower(Transaction.counterparty))
        .order_by(func.max(Transaction.spent_at).desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def recent_currencies(session: AsyncSession, space_id: int, limit: int) -> list[str]:
    stmt = (
        select(Transaction.original_currency)
        .where(Transaction.space_id == space_id, Transaction.deleted_at.is_(None))
        .group_by(Transaction.original_currency)
        .order_by(func.max(Transaction.created_at).desc())
        .limit(limit)
    )
    return [code.strip() for code in (await session.execute(stmt)).scalars()]
