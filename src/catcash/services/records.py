"""Создание, правка и удаление расходов и доходов (SPEC 8.4, 8.6). Без aiogram."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import BudgetAllocation, Category, Space, Transaction
from catcash.llm.parser import ParseContext
from catcash.llm.schemas import ParsedMessage
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import budgets, currency, timeutil

TX_TYPES = {"expense": "EXPENSE", "income": "INCOME"}
INTENTS = {v: k for k, v in TX_TYPES.items()}


class RecordTypeChangeError(Exception):
    """Тип записи (расход/доход) при правке не меняется (SPEC 7.6)."""


@dataclass(frozen=True)
class Catalog:
    """Справочник спейса для разбора и карточек."""

    categories: list[Category]
    members: list[str]

    def of_kind(self, kind: str) -> list[Category]:
        return [c for c in self.categories if c.kind == kind]

    def names(self, kind: str = "expense") -> list[str]:
        return [c.name for c in self.of_kind(kind)]

    def default(self, kind: str = "expense") -> Category:
        """«Другое» среди расходных, «Прочие доходы» среди доходных."""
        return next(c for c in self.of_kind(kind) if c.is_default)

    def by_name(self, name: str | None, kind: str | None = None) -> Category | None:
        return next((c for c in self.categories if c.name == name and kind in (None, c.kind)), None)

    def by_id(self, category_id: int | None) -> Category | None:
        return next((c for c in self.categories if c.id == category_id), None)


async def load_catalog(session: AsyncSession, space: Space) -> Catalog:
    categories = await categories_repo.list_active(session, space.id)
    members = await spaces_repo.list_active_member_names(session, space.id)
    return Catalog(categories, members)


async def parse_context(
    session: AsyncSession, space: Space, catalog: Catalog, moment: datetime
) -> ParseContext:
    return ParseContext(
        today=timeutil.local_date(moment, space.timezone),
        timezone=space.timezone,
        base_currency=space.base_currency,
        categories=catalog.names("expense"),
        default_category=catalog.default("expense").name,
        income_categories=catalog.names("income"),
        default_income_category=catalog.default("income").name,
        members=catalog.members if space.type == "family" else [],
        supported_currencies=await currency.supported_currencies(session),
        language=space.language,
    )


def _spent_at(parsed: ParsedMessage, space: Space, fallback: datetime) -> datetime:
    if parsed.date is None:
        return fallback
    if parsed.date == timeutil.local_date(fallback, space.timezone):
        return fallback  # тот же день — сохраняем точное время
    return timeutil.local_noon_utc(parsed.date, space.timezone)


async def default_currency(session: AsyncSession, space: Space, user_id: int) -> str:
    """Валюта, если в тексте её нет: /currency участника → базовая валюта спейса (SPEC 8.4)."""
    member = await spaces_repo.get_active_member(session, space.id, user_id)
    if member is not None and member.input_currency:
        return member.input_currency.strip()
    return space.base_currency


async def _money_fields(
    session: AsyncSession,
    space: Space,
    parsed: ParsedMessage,
    spent_at: datetime,
    fallback_currency: str,
) -> dict[str, Any]:
    """UnsupportedCurrencyError — нет курса для валюты записи или базовой."""
    assert parsed.amount is not None
    original_currency = parsed.currency or fallback_currency
    conversion = await currency.convert(
        session,
        parsed.amount,
        original_currency,
        space.base_currency,
        timeutil.local_date(spent_at, space.timezone),
    )
    return {
        "original_amount": parsed.amount,
        "original_currency": original_currency,
        "exchange_rate": conversion.rate,
        "base_amount": conversion.base_amount,
        "rate_date": conversion.rate_date,
    }


def _category_id(parsed: ParsedMessage, catalog: Catalog) -> int:
    """Категория по kind записи; неизвестная — категория по умолчанию этого kind."""
    kind = "income" if parsed.intent == "income" else "expense"
    category = catalog.by_name(parsed.category, kind) or catalog.default(kind)
    return category.id


async def create_transaction(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    parsed: ParsedMessage,
    *,
    author_id: int,
    raw_text: str,
    message_sent_at: datetime,
    source_chat_id: int,
    source_message_id: int,
    inbound_message_id: int | None,
    now: datetime,
) -> Transaction:
    """parsed — после postprocess, intent expense или income."""
    spent_at = _spent_at(parsed, space, message_sent_at)
    await budgets.ensure_period_for(session, space, spent_at, now)
    return await transactions_repo.create(
        session,
        space_id=space.id,
        user_id=author_id,
        inbound_message_id=inbound_message_id,
        type=TX_TYPES[parsed.intent],
        category_id=_category_id(parsed, catalog),
        note=parsed.note,
        raw_text=raw_text,
        spent_at=spent_at,
        message_sent_at=message_sent_at,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        **await _money_fields(
            session, space, parsed, spent_at, await default_currency(session, space, author_id)
        ),
    )


async def update_transaction(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    tx: Transaction,
    parsed: ParsedMessage,
    *,
    editor_id: int,
    now: datetime,
    fallback_currency: str,
    raw_text: str | None = None,
) -> Transaction:
    """Полная правка записи (reply на карточку, редактирование исходного сообщения).

    fallback_currency — валюта, если модель её не вернула.
    """
    if TX_TYPES.get(parsed.intent) != tx.type:
        raise RecordTypeChangeError
    spent_at = _spent_at(parsed, space, tx.spent_at if parsed.date else tx.message_sent_at)
    await budgets.ensure_period_for(session, space, spent_at, now)
    values: dict[str, Any] = {
        "category_id": _category_id(parsed, catalog),
        "note": parsed.note,
        "spent_at": spent_at,
        "updated_by_user_id": editor_id,
        **await _money_fields(session, space, parsed, spent_at, fallback_currency),
    }
    if raw_text is not None:
        values["raw_text"] = raw_text
    await transactions_repo.update_fields(session, space.id, tx.id, **values)
    await session.refresh(tx)
    return tx


async def set_category(
    session: AsyncSession, space: Space, tx: Transaction, category_id: int, editor_id: int
) -> bool:
    category = await categories_repo.get(session, space.id, category_id)
    kind = "income" if tx.type == "INCOME" else "expense"
    if category is None or category.is_archived or category.kind != kind:
        return False
    await transactions_repo.update_fields(
        session, space.id, tx.id, category_id=category.id, updated_by_user_id=editor_id
    )
    await session.refresh(tx)
    return True


async def soft_delete(
    session: AsyncSession, space: Space, tx: Transaction, editor_id: int, now: datetime
) -> None:
    await transactions_repo.update_fields(
        session, space.id, tx.id, deleted_at=now, updated_by_user_id=editor_id
    )
    await session.refresh(tx)


def snapshot(tx: Transaction, catalog: Catalog, space: Space) -> dict[str, Any]:
    """Текущие значения записи для промпта правки (SPEC 7.6)."""
    category = catalog.by_id(tx.category_id)
    return {
        "intent": INTENTS[tx.type],
        "amount": str(tx.original_amount),
        "currency": tx.original_currency,
        "category": category.name if category else None,
        "note": tx.note,
        "date": timeutil.local_date(tx.spent_at, space.timezone).isoformat(),
    }


# --- добавки из экстра-баланса «+2000 продукты» (SPEC 8.5) ---


async def create_allocation(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    parsed: ParsedMessage,
    *,
    author_id: int,
    raw_text: str,
    source_chat_id: int,
    source_message_id: int,
    inbound_message_id: int | None,
    now: datetime,
) -> BudgetAllocation:
    """Добавка всегда в текущий открытый период, курс — на сегодня."""
    period = await budgets.ensure_open_period(session, space, now)
    category = catalog.by_name(parsed.category, "expense")
    assert category is not None, "postprocess гарантирует категорию у allocate"
    money = await _money_fields(
        session, space, parsed, now, await default_currency(session, space, author_id)
    )
    money.pop("rate_date")
    return await budgets_repo.create_allocation(
        session,
        space_id=space.id,
        budget_period_id=period.id,
        category_id=category.id,
        user_id=author_id,
        inbound_message_id=inbound_message_id,
        raw_text=raw_text,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        **money,
    )


async def update_allocation(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    allocation: BudgetAllocation,
    parsed: ParsedMessage,
    *,
    fallback_currency: str,
    raw_text: str | None = None,
) -> BudgetAllocation:
    if parsed.intent != "allocate":
        raise RecordTypeChangeError
    category = catalog.by_name(parsed.category, "expense")
    assert category is not None
    money = await _money_fields(session, space, parsed, allocation.created_at, fallback_currency)
    money.pop("rate_date")
    values: dict[str, Any] = {"category_id": category.id, **money}
    if raw_text is not None:
        values["raw_text"] = raw_text
    await budgets_repo.update_allocation(session, space.id, allocation.id, **values)
    await session.refresh(allocation)
    return allocation


async def delete_allocation(
    session: AsyncSession, space: Space, allocation: BudgetAllocation, now: datetime
) -> None:
    await budgets_repo.update_allocation(session, space.id, allocation.id, deleted_at=now)
    await session.refresh(allocation)


def allocation_snapshot(allocation: BudgetAllocation, catalog: Catalog) -> dict[str, Any]:
    category = catalog.by_id(allocation.category_id)
    return {
        "intent": "allocate",
        "amount": str(allocation.original_amount),
        "currency": allocation.original_currency.strip(),
        "category": category.name if category else None,
        "note": None,
        "date": None,
    }
