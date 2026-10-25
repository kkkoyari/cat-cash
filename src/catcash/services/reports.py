"""Отчёты, вопросы свободным текстом и выгрузка (SPEC 8.8, 8.9). Без aiogram."""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from catcash import i18n
from catcash.db.models import Category, Space, Transaction, User
from catcash.llm.schemas import Query
from catcash.repositories import categories as categories_repo
from catcash.repositories import spaces as spaces_repo
from catcash.repositories import transactions as transactions_repo
from catcash.repositories.transactions import Filters
from catcash.services import timeutil

LIST_LIMIT = 20

# Периоды в /report и /export понимаются на обоих языках, независимо от языка спейса (SPEC 16).
MONTH_STEMS = ("янв", "фев", "мар", "апр", "ма", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
MONTH_STEMS_EN = (
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
)
WEEK_WORDS = ("неделя", "неделю", "week", "last week")
LAST_MONTH_WORDS = ("прошлый месяц", "прошлый", "last month")


@dataclass(frozen=True)
class Period:
    """Интервал [start, end) в UTC и подпись для текста."""

    start: datetime
    end: datetime
    first_day: date  # местные даты, включительно
    last_day: date
    month: int | None = None  # если это месяц — его номер (для «за сентябрь»)


def _local_midnight(day: date, tz: str) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(tz)).astimezone(UTC)


def days_period(first: date, last: date, tz: str) -> Period:
    return Period(
        _local_midnight(first, tz), _local_midnight(last + timedelta(days=1), tz), first, last
    )


def budget_month(space: Space, local_day: date) -> Period:
    """Бюджетный месяц спейса, содержащий local_day; month — его «имя» (середина периода)."""
    start, end = timeutil.period_bounds(local_day, space.timezone, space.month_start_day)
    first = timeutil.local_date(start, space.timezone)
    last = timeutil.local_date(end - timedelta(seconds=1), space.timezone)
    middle = timeutil.local_date(start + (end - start) / 2, space.timezone)
    return Period(start, end, first, last, middle.month)


def named_month(space: Space, month: int, year: int) -> Period:
    """«сентябрь» — бюджетный месяц, на который приходится 15-е число (совпадает с подписями)."""
    return budget_month(space, date(year, month, 15))


def parse_period(text: str, space: Space, today: date) -> Period | None:
    """Период для /report и /export без LLM: пусто, «неделя» / «week», «прошлый месяц» /
    «last month», «сентябрь» / «september», «2026-09». None — не понял.
    """
    arg = text.strip().lower()
    if not arg:
        return budget_month(space, today)
    if arg in WEEK_WORDS:
        return days_period(today - timedelta(days=6), today, space.timezone)
    if arg in LAST_MONTH_WORDS:
        current = budget_month(space, today)
        return budget_month(space, current.first_day - timedelta(days=1))
    if match := re.fullmatch(r"(\d{4})-(\d{1,2})", arg):
        year, month = int(match.group(1)), int(match.group(2))
        return named_month(space, month, year) if 1 <= month <= 12 else None
    for number, (stem, stem_en) in enumerate(zip(MONTH_STEMS, MONTH_STEMS_EN, strict=True), 1):
        russian = arg.startswith(stem) and (stem != "ма" or arg.startswith(("май", "мая")))
        if russian or arg.startswith(stem_en):
            year = today.year if number <= today.month else today.year - 1
            return named_month(space, number, year)
    return None


# --- вопросы свободным текстом ---


@dataclass
class QueryAnswer:
    """Результат одного из заранее написанных запросов (LLM SQL не пишет)."""

    metric: str
    type: str
    period: Period
    category: Category | None
    member: User | None
    text: str | None
    total: Decimal = Decimal(0)
    count: int = 0
    rows: list[Transaction] = field(default_factory=list)


def query_is_valid(query: Query | None) -> bool:
    if query is None:
        return False
    return not (query.date_from and query.date_to and query.date_from > query.date_to)


async def answer_query(
    session: AsyncSession, space: Space, query: Query, today: date
) -> QueryAnswer:
    """sum / list / count с фильтрами по типу, категории, периоду, участнику и тексту."""
    categories = await categories_repo.list_all(session, space.id)
    category = next((c for c in categories if c.name == query.category), None)
    member = None
    if query.member and space.type == "family":
        members = await spaces_repo.list_active_members(session, space.id)
        member = next((u for u in members if u.first_name == query.member), None)

    if query.date_from is None and query.date_to is None:
        period = budget_month(space, today)
    else:
        first = query.date_from or date(2000, 1, 1)
        period = days_period(first, query.date_to or today, space.timezone)

    # без явного типа: по категории (доходная — доходы), иначе расходы
    tx_type = query.type or ("INCOME" if category and category.kind == "income" else "EXPENSE")
    filters = Filters(
        start=period.start,
        end=period.end,
        type=tx_type,
        category_id=category.id if category else None,
        user_id=member.id if member else None,
        text=(query.text or "").strip() or None,
    )
    total, count = await transactions_repo.aggregate(session, space.id, filters)
    answer = QueryAnswer(
        query.metric, tx_type, period, category, member, filters.text, Decimal(total), count
    )
    if query.metric == "list":
        answer.rows = await transactions_repo.search(session, space.id, filters, LIST_LIMIT)
    return answer


# --- /report ---


@dataclass
class Report:
    period: Period
    income: Decimal
    expense: Decimal
    by_category: list[tuple[Category, Decimal]]  # расходы, по убыванию
    income_by_category: list[tuple[Category, Decimal]]
    by_member: list[tuple[User, Decimal]]  # только для семьи
    previous: "Report | None" = None  # тот же отчёт за предыдущий период (SPEC 14.1)

    @property
    def net(self) -> Decimal:
        return self.income - self.expense


def previous_period(space: Space, period: Period) -> Period:
    """Месяц — прошлый бюджетный месяц; любой другой интервал — столько же дней перед ним."""
    if period.month is not None:
        return budget_month(space, period.first_day - timedelta(days=1))
    days = (period.last_day - period.first_day).days + 1
    return days_period(
        period.first_day - timedelta(days=days),
        period.first_day - timedelta(days=1),
        space.timezone,
    )


async def build_report(
    session: AsyncSession, space: Space, period: Period, compare: bool = True
) -> Report:
    """Отчёт за период; compare — с тем же отчётом за предыдущий период."""
    expenses = Filters(start=period.start, end=period.end, type="EXPENSE")
    income, _ = await transactions_repo.aggregate(
        session, space.id, Filters(start=period.start, end=period.end, type="INCOME")
    )
    expense, _ = await transactions_repo.aggregate(session, space.id, expenses)
    categories = {c.id: c for c in await categories_repo.list_all(session, space.id)}

    async def split(filters: Filters) -> list[tuple[Category, Decimal]]:
        totals = await transactions_repo.totals_by(session, space.id, filters, "category_id")
        items = [(categories[cid], Decimal(t)) for cid, t in totals.items() if cid in categories]
        return sorted(items, key=lambda item: item[1], reverse=True)

    by_category = await split(expenses)
    income_by_category = await split(Filters(start=period.start, end=period.end, type="INCOME"))
    by_member: list[tuple[User, Decimal]] = []
    if space.type == "family":
        totals = await transactions_repo.totals_by(session, space.id, expenses, "user_id")
        members = {u.id: u for u in await spaces_repo.list_active_members(session, space.id)}
        for user_id, total in sorted(totals.items(), key=lambda item: item[1], reverse=True):
            user = members.get(user_id) or await session.get(User, user_id)
            if user is not None:
                by_member.append((user, Decimal(total)))
    report = Report(
        period, Decimal(income), Decimal(expense), by_category, income_by_category, by_member
    )
    if compare:
        previous = await build_report(session, space, previous_period(space, period), False)
        if previous.income or previous.expense:
            report.previous = previous
    return report


# --- /export ---

CSV_COLUMNS = (
    "date_local", "type", "category", "amount", "currency",
    "base_amount", "base_currency", "note", "author", "raw_text",
)  # fmt: skip


async def export_csv(session: AsyncSession, space: Space, period: Period) -> bytes:
    """CSV для Excel, UTF-8 с BOM (SPEC 8.9): по-русски — «;» и десятичная запятая,
    по-английски — «,» и точка (SPEC 16).
    """
    t = i18n.get(space.language)

    def number(value: Decimal) -> str:
        return f"{value:.2f}".replace(".", t.DECIMAL_SEP)

    rows = await transactions_repo.for_export(
        session, space.id, Filters(start=period.start, end=period.end)
    )
    categories = {c.id: c for c in await categories_repo.list_all(session, space.id)}
    users: dict[int, User | None] = {}
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=t.CSV_DELIMITER, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for tx in rows:
        if tx.user_id not in users:
            users[tx.user_id] = await session.get(User, tx.user_id)
        author = users[tx.user_id]
        category = categories.get(tx.category_id) if tx.category_id else None
        writer.writerow(
            (
                timeutil.local_date(tx.spent_at, space.timezone).isoformat(),
                t.TYPE_LABELS[tx.type],
                category.name if category else "",
                number(tx.original_amount),
                tx.original_currency.strip(),
                number(tx.base_amount),
                space.base_currency,
                tx.note or "",
                author.first_name if author else "",
                tx.raw_text,
            )
        )
    return "﻿".encode() + buffer.getvalue().encode("utf-8")
