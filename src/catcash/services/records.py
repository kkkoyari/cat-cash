"""Создание, правка и удаление расходов, доходов, накоплений и долгов (SPEC 8.4, 8.6).

Без aiogram.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.db.models import BudgetAllocation, Category, Space, Transaction
from catcash.llm.parser import HINT_INTENTS, Hint, ParseContext
from catcash.llm.schemas import ParsedMessage
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import hints as hints_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import budgets, currency, events, spaces, timeutil

TX_TYPES = {"expense": "EXPENSE", "income": "INCOME", "saving": "SAVING", "debt": "DEBT"}
INTENTS = {v: k for k, v in TX_TYPES.items()}
# kind категории по типу записи; у долга категории нет
CATEGORY_KINDS = {"EXPENSE": "expense", "INCOME": "income", "SAVING": "savings"}


class MissingCategoryError(Exception):
    """У спейса нет категории нужного вида (например, фондов накоплений)."""


class FundShortError(Exception):
    """Перенос между фондами: в фонде-источнике меньше переносимой суммы (specs/v2 В21)."""

    def __init__(self, fund: Category, available: Decimal) -> None:
        super().__init__(fund.name)
        self.fund = fund
        self.available = available


class RecordTypeChangeError(Exception):
    """Тип записи (расход/доход) при правке не меняется (SPEC 7.6)."""


@dataclass(frozen=True)
class Catalog:
    """Справочник спейса для разбора и карточек."""

    categories: list[Category]
    members: list[str]
    counterparties: list[str] = field(default_factory=list)  # должники (В6)

    def of_kind(self, kind: str) -> list[Category]:
        return [c for c in self.categories if c.kind == kind]

    def names(self, kind: str = "expense") -> list[str]:
        return [c.name for c in self.of_kind(kind)]

    def default(self, kind: str = "expense") -> Category:
        """«Другое» среди расходных, «Прочие доходы» среди доходных, «Инвестиции» у фондов."""
        return next(c for c in self.of_kind(kind) if c.is_default)

    def default_or_none(self, kind: str) -> Category | None:
        return next((c for c in self.of_kind(kind) if c.is_default), None)

    def by_key(self, key: str) -> Category | None:
        return next((c for c in self.categories if c.default_key == key), None)

    def by_name(self, name: str | None, kind: str | None = None) -> Category | None:
        return next((c for c in self.categories if c.name == name and kind in (None, c.kind)), None)

    def by_id(self, category_id: int | None) -> Category | None:
        return next((c for c in self.categories if c.id == category_id), None)


async def load_catalog(session: AsyncSession, space: Space) -> Catalog:
    categories = await categories_repo.list_active(session, space.id)
    members = await spaces_repo.list_active_member_names(session, space.id)
    counterparties = await transactions_repo.counterparties(session, space.id)
    return Catalog(categories, members, counterparties)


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
        savings_categories=catalog.names("savings"),
        default_savings_category=(
            fund.name if (fund := catalog.default_or_none("savings")) else None
        ),
        counterparties=catalog.counterparties,
        hints=tuple(
            Hint(
                h.key,
                HINT_INTENTS[h.type],
                (c.name if (c := catalog.by_id(h.category_id)) else None),
            )
            for h in await hints_repo.list_hints(session, space.id)
            if h.type in HINT_INTENTS
        ),
        currency_aliases=await hints_repo.aliases(session, space.id),
        hidden_categories=[
            c.name
            for c in await spaces.catalog_hidden(session, space)
            if c.suggest_declined_at is None
        ],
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


def _category_id(parsed: ParsedMessage, catalog: Catalog) -> int | None:
    """Категория по kind записи; неизвестная — категория по умолчанию этого kind."""
    kind = CATEGORY_KINDS.get(TX_TYPES[parsed.intent])
    if kind is None:
        return None
    category = (
        catalog.by_name(parsed.category, kind)
        or catalog.default_or_none(kind)
        or next(iter(catalog.of_kind(kind)), None)
    )
    if category is None:  # спейс без фондов (до миграции) — в накопления не записать
        raise MissingCategoryError(kind)
    return category.id


def _direction_fields(parsed: ParsedMessage) -> dict[str, Any]:
    """direction и counterparty — только у накоплений и долгов (specs/v2 В5, В6)."""
    if parsed.intent == "saving":
        return {"direction": parsed.direction or "out", "counterparty": None}
    if parsed.intent == "debt":
        return {"direction": parsed.direction or "out", "counterparty": parsed.counterparty}
    return {"direction": None, "counterparty": None}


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
    first = not await transactions_repo.space_has_entries(session, space.id)
    money = await _money_fields(
        session, space, parsed, spent_at, await default_currency(session, space, author_id)
    )
    source = _transfer_source(parsed, catalog)
    if source is not None:
        funds = await transactions_repo.fund_balances(session, space.id)
        available = max(Decimal(funds.get(source.id) or 0), Decimal(0))
        if available < money["base_amount"]:
            raise FundShortError(source, available)
    tx = await transactions_repo.create(
        session,
        space_id=space.id,
        user_id=author_id,
        inbound_message_id=inbound_message_id,
        type=TX_TYPES[parsed.intent],
        category_id=_category_id(parsed, catalog),
        **_direction_fields(parsed),
        note=parsed.note,
        raw_text=raw_text,
        spent_at=spent_at,
        message_sent_at=message_sent_at,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
        **money,
    )
    if source is not None:  # вторая половина переноса — без своей карточки
        await transactions_repo.create(
            session,
            space_id=space.id,
            user_id=author_id,
            inbound_message_id=inbound_message_id,
            type="SAVING",
            category_id=source.id,
            direction="in",
            counterparty=None,
            note=parsed.note,
            raw_text=raw_text,
            spent_at=spent_at,
            message_sent_at=message_sent_at,
            source_chat_id=source_chat_id,
            source_message_id=source_message_id,
            **money,
        )
    if first:
        await events.track(
            session, "first_record", user_id=author_id, space_id=space.id, type=tx.type
        )
    return tx


def _transfer_source(parsed: ParsedMessage, catalog: Catalog) -> Category | None:
    """Фонд-источник переноса «из накоплений в подушку» или None (specs/v2 В21)."""
    if parsed.intent != "saving" or parsed.direction != "out" or not parsed.from_category:
        return None
    source = catalog.by_name(parsed.from_category, "savings")
    target = catalog.by_name(parsed.category, "savings")
    return source if source is not None and source != target else None


async def split_withdrawal(
    session: AsyncSession, space: Space, catalog: Catalog, tx: Transaction
) -> Transaction | None:
    """Из фонда забрали больше, чем в нём было (проценты, рост): фонд не уходит в минус,
    разница — доход «Проценты и кэшбэк» в базовой валюте (specs/v2 В5).

    Возвращает запись дохода; если фонд был пуст, сама запись становится доходом (None).
    """
    if tx.type != "SAVING" or tx.direction != "in":
        return None
    funds = await transactions_repo.fund_balances(session, space.id, exclude_id=tx.id)
    fund = max(Decimal(funds.get(tx.category_id) or 0), Decimal(0))
    excess = tx.base_amount - fund
    if excess <= 0:
        return None
    interest = catalog.by_key("interest") or catalog.default("income")
    if fund == 0:
        await transactions_repo.update_fields(
            session, space.id, tx.id, type="INCOME", direction=None, category_id=interest.id
        )
        await session.refresh(tx)
        return None
    await transactions_repo.update_fields(
        session, space.id, tx.id,
        original_amount=fund, original_currency=space.base_currency, exchange_rate=Decimal(1),
        base_amount=fund,
    )  # fmt: skip
    await session.refresh(tx)
    return await transactions_repo.create(
        session,
        space_id=space.id,
        user_id=tx.user_id,
        inbound_message_id=tx.inbound_message_id,
        type="INCOME",
        category_id=interest.id,
        original_amount=excess,
        original_currency=space.base_currency,
        exchange_rate=Decimal(1),
        base_amount=excess,
        rate_date=tx.rate_date,
        note=tx.note,
        raw_text=tx.raw_text,
        spent_at=tx.spent_at,
        message_sent_at=tx.message_sent_at,
        source_chat_id=tx.source_chat_id,
        source_message_id=tx.source_message_id,
    )


async def attached(session: AsyncSession, space: Space, tx: Transaction) -> list[Transaction]:
    """Записи без своей карточки, созданные вместе с этой: доход-«проценты» при снятии из фонда
    (В5) и снятие из фонда-источника при переносе (В21). Та же исходная запись."""
    if tx.type != "SAVING" or tx.source_chat_id is None or tx.source_message_id is None:
        return []
    siblings = await transactions_repo.list_by_source(
        session, space.id, tx.source_chat_id, tx.source_message_id
    )
    # созданы той же транзакцией (created_at = now() транзакции): при переразборе сообщения
    # у старой и новой записи один source_message_id, но чужую половину трогать нельзя
    return [
        x
        for x in siblings
        if x.id != tx.id
        and x.type in ("INCOME", "SAVING")
        and x.bot_message_id is None
        and x.created_at == tx.created_at
    ]


async def transfer_source(
    session: AsyncSession, space: Space, tx: Transaction
) -> Transaction | None:
    """Снятие из фонда-источника, если запись — перенос между фондами (В21)."""
    if tx.direction != "out":
        return None
    return next((x for x in await attached(session, space, tx) if x.type == "SAVING"), None)


async def sync_transfer(session: AsyncSession, space: Space, tx: Transaction) -> None:
    """После правки переноса: сумма, валюта и дата источника — как у карточки; если запись
    больше не пополнение фонда (тип сменили, удалили) — источник удаляется."""
    if tx.source_chat_id is None or tx.source_message_id is None:
        return
    siblings = await transactions_repo.list_by_source(
        session, space.id, tx.source_chat_id, tx.source_message_id
    )
    sources = [
        x for x in siblings
        if x.id != tx.id and x.type == "SAVING" and x.direction == "in"
        and x.bot_message_id is None and x.created_at == tx.created_at
    ]  # fmt: skip
    keep = tx.deleted_at is None and tx.type == "SAVING" and tx.direction == "out"
    for source in sources:
        if not keep:
            await transactions_repo.update_fields(
                session, space.id, source.id, deleted_at=tx.deleted_at or datetime.now(UTC)
            )
            continue
        await transactions_repo.update_fields(
            session, space.id, source.id,
            original_amount=tx.original_amount, original_currency=tx.original_currency,
            exchange_rate=tx.exchange_rate, base_amount=tx.base_amount, rate_date=tx.rate_date,
            spent_at=tx.spent_at,
        )  # fmt: skip


async def fund_balances(session: AsyncSession, space: Space) -> list[tuple[Category, Decimal]]:
    """Фонды с ненулевым остатком, по порядку справочника — для /budget и /report."""
    funds = await transactions_repo.fund_balances(session, space.id)
    categories = await categories_repo.list_all(session, space.id)
    return [
        (c, Decimal(funds[c.id]))
        for c in categories
        if c.kind == "savings" and Decimal(funds.get(c.id) or 0) != 0
    ]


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
        **_direction_fields(parsed),
        "note": parsed.note,
        "spent_at": spent_at,
        "updated_by_user_id": editor_id,
        **await _money_fields(session, space, parsed, spent_at, fallback_currency),
    }
    if raw_text is not None:
        values["raw_text"] = raw_text
    await transactions_repo.update_fields(session, space.id, tx.id, **values)
    await session.refresh(tx)
    await sync_transfer(session, space, tx)
    return tx


async def set_category(
    session: AsyncSession, space: Space, tx: Transaction, category_id: int, editor_id: int
) -> bool:
    category = await categories_repo.get(session, space.id, category_id)
    kind = CATEGORY_KINDS.get(tx.type)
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
    for extra in await attached(session, space, tx):  # «проценты» уходят вместе со снятием
        await transactions_repo.update_fields(
            session, space.id, extra.id, deleted_at=now, updated_by_user_id=editor_id
        )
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
        "direction": tx.direction,
        "counterparty": tx.counterparty,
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


# --- правка кнопками: тип, сумма, валюта, в бюджет (specs/v2 В7) ---


async def change_type(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    tx: Transaction,
    intent: str,
    *,
    editor_id: int,
    counterparty: str | None = None,
) -> Transaction:
    """Расход ↔ доход ↔ накопления ↔ долг: категория — по умолчанию нового вида."""
    new_type = TX_TYPES[intent]
    kind = CATEGORY_KINDS.get(new_type)
    category = None
    if kind is not None:
        category = catalog.default_or_none(kind) or next(iter(catalog.of_kind(kind)), None)
        if category is None:
            raise MissingCategoryError(kind)
    await transactions_repo.update_fields(
        session,
        space.id,
        tx.id,
        type=new_type,
        category_id=category.id if category else None,
        direction="out" if new_type in ("SAVING", "DEBT") else None,
        counterparty=counterparty if new_type == "DEBT" else None,
        updated_by_user_id=editor_id,
    )
    await session.refresh(tx)
    await sync_transfer(session, space, tx)
    return tx


async def set_money(
    session: AsyncSession,
    space: Space,
    tx: Transaction,
    *,
    editor_id: int,
    amount: Decimal | None = None,
    code: str | None = None,
) -> Transaction:
    """Новая сумма или валюта: курс и base_amount пересчитываются на дату записи."""
    parsed = ParsedMessage(
        intent="expense",
        amount=amount if amount is not None else tx.original_amount,
        currency=code or tx.original_currency.strip(),
    )
    values = await _money_fields(session, space, parsed, tx.spent_at, tx.original_currency)
    await transactions_repo.update_fields(
        session, space.id, tx.id, updated_by_user_id=editor_id, **values
    )
    await session.refresh(tx)
    await sync_transfer(session, space, tx)
    return tx


async def to_allocation(
    session: AsyncSession,
    space: Space,
    catalog: Catalog,
    tx: Transaction,
    *,
    editor_id: int,
    now: datetime,
) -> BudgetAllocation | None:
    """Запись → добавка в бюджет категории (тот же source_message_id); None — нельзя:
    у записи нет исходного сообщения."""
    if tx.source_chat_id is None or tx.source_message_id is None:
        return None
    category = catalog.by_id(tx.category_id)
    if category is None or category.kind != "expense":
        category = catalog.default("expense")
    parsed = ParsedMessage(
        intent="allocate",
        amount=tx.original_amount,
        currency=tx.original_currency.strip(),
        category=category.name,
    )
    allocation = await create_allocation(
        session, space, catalog, parsed,
        author_id=tx.user_id, raw_text=tx.raw_text, source_chat_id=tx.source_chat_id,
        source_message_id=tx.source_message_id, inbound_message_id=tx.inbound_message_id, now=now,
    )  # fmt: skip
    await soft_delete(session, space, tx, editor_id, now)
    return allocation


async def recent_currencies(session: AsyncSession, space: Space, limit: int = 3) -> list[str]:
    """Последние валюты записей спейса, кроме базовой — для меню «Валюта»."""
    codes = await transactions_repo.recent_currencies(session, space.id, limit + 1)
    return [c for c in codes if c != space.base_currency][:limit]
