"""Периоды, лимиты, экстра-баланс (SPEC 6.1, 6.2)."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from catcash.amounts import evaluate as evaluate_amount
from catcash.db.models import BudgetPeriod, Category, Space
from catcash.repositories import budgets as budgets_repo
from catcash.repositories import categories as categories_repo
from catcash.repositories import jobs as jobs_repo
from catcash.repositories import transactions as transactions_repo
from catcash.services import timeutil


async def ensure_open_period(
    session: AsyncSession, space: Space, now: datetime, not_before: datetime | None = None
) -> BudgetPeriod:
    """Возвращает открытый период спейса; если его нет — открывает текущий по шаблону.

    not_before — конец предыдущего периода: после смены пояса или дня начала месяца новый
    период начинается ровно там, где кончился прежний (переходный период короче месяца).
    Закрытие истёкшего периода — задача period_roll, здесь не делается.
    """
    period = await budgets_repo.get_open_period(session, space.id)
    if period is not None:
        return period
    start, end = timeutil.period_bounds(
        timeutil.local_date(now, space.timezone), space.timezone, space.month_start_day
    )
    if not_before is not None and start != not_before:
        start = not_before
        if end <= start:
            _, end = timeutil.period_bounds(
                timeutil.local_date(start, space.timezone), space.timezone, space.month_start_day
            )
    period = await budgets_repo.create_period(session, space.id, start, end, "open")
    await budgets_repo.copy_defaults_to_limits(session, space.id, period.id)
    return period


async def realign_open_period(
    session: AsyncSession, space: Space, now: datetime
) -> BudgetPeriod | None:
    """Пересчитывает открытый период под текущие пояс и день начала месяца — сразу (specs/v2 В3).

    Конец — конец периода, в который по новым настройкам попадает сегодняшний день. Начало
    не трогаем (это конец прошлого периода, записи текущего не теряются), кроме спейса без
    записей: у него период пересчитывается целиком (онбординг).
    """
    period = await budgets_repo.get_open_period(session, space.id)
    if period is None:
        return None
    start, end = timeutil.period_bounds(
        timeutil.local_date(now, space.timezone), space.timezone, space.month_start_day
    )
    if await transactions_repo.space_has_records(session, space.id):
        start = period.period_start
    if (period.period_start, period.period_end) != (start, end):
        await budgets_repo.set_period_bounds(session, space.id, period.id, start, end)
        await session.refresh(period)
    return period


async def ensure_period_for(
    session: AsyncSession, space: Space, moment: datetime, now: datetime
) -> BudgetPeriod | None:
    """Период, в который попадает трата (SPEC 6.2).

    Трата раньше открытого периода, для месяца которой периода нет, создаёт закрытый период
    с пустыми лимитами. Трата после конца открытого периода ждёт period_roll (этап 4).
    """
    period = await budgets_repo.find_period_covering(session, space.id, moment)
    if period is not None:
        return period
    open_period = await ensure_open_period(session, space, now)
    if moment >= open_period.period_end:
        return None
    start, end = timeutil.period_bounds(
        timeutil.local_date(moment, space.timezone), space.timezone, space.month_start_day
    )
    # Пояс или день начала месяца могли смениться: не залезаем на соседние периоды.
    end = min(end, open_period.period_start)
    return await budgets_repo.create_period(session, space.id, start, end, "closed")


async def balance(session: AsyncSession, space_id: int) -> Decimal:
    """Реальные движения денег: доходы − расходы ± накопления, долги, сверки (SPEC 6.1).

    Бюджет и добавки в бюджет баланс не меняют. Не хранится, считается.
    """
    return Decimal(await transactions_repo.balance(session, space_id))


@dataclass(frozen=True)
class CategoryLine:
    category: Category
    limit: Decimal
    allocated: Decimal
    spent: Decimal

    @property
    def budget(self) -> Decimal:
        return self.limit + self.allocated


@dataclass(frozen=True)
class PeriodSummary:
    period: BudgetPeriod
    lines: list[CategoryLine]  # категории с бюджетом > 0, по порядку справочника
    unbudgeted: list[CategoryLine]  # без бюджета, но с расходами
    spent_total: Decimal  # все расходы периода, включая категории без лимита

    @property
    def budget_total(self) -> Decimal:
        return sum((line.budget for line in self.lines), Decimal(0))

    @property
    def leftover(self) -> Decimal:
        return self.budget_total - self.spent_total

    @property
    def planned_left(self) -> Decimal:
        """Сколько ещё собираются потратить по плану: Σ max(бюджет − потрачено, 0)."""
        return sum((max(line.budget - line.spent, Decimal(0)) for line in self.lines), Decimal(0))


def _dec(value: object) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal(0)


async def period_summary(
    session: AsyncSession, space: Space, period: BudgetPeriod
) -> PeriodSummary:
    """Бюджет и расходы периода по категориям — формулы SPEC 6.1."""
    limits = await budgets_repo.limits_by_category(session, space.id, period.id)
    allocated = await budgets_repo.allocated_by_category(session, space.id, period.id)
    spent = await transactions_repo.spent_by_category(
        session, space.id, period.period_start, period.period_end
    )
    categories = await categories_repo.list_all(session, space.id)
    lines, unbudgeted = [], []
    for category in categories:
        line = CategoryLine(
            category,
            _dec(limits.get(category.id)),
            _dec(allocated.get(category.id)),
            _dec(spent.get(category.id)),
        )
        if line.budget > 0:
            lines.append(line)
        elif line.spent > 0:
            unbudgeted.append(line)
    spent_total = sum((_dec(v) for v in spent.values()), Decimal(0))
    return PeriodSummary(period, lines, unbudgeted, spent_total)


async def category_status(
    session: AsyncSession, space: Space, period: BudgetPeriod, category_id: int
) -> tuple[Decimal, Decimal]:
    """(cat_budget, cat_spent) категории в периоде."""
    limits = await budgets_repo.limits_by_category(session, space.id, period.id)
    allocated = await budgets_repo.allocated_by_category(session, space.id, period.id)
    spent = await transactions_repo.spent_by_category(
        session, space.id, period.period_start, period.period_end
    )
    budget = _dec(limits.get(category_id)) + _dec(allocated.get(category_id))
    return budget, _dec(spent.get(category_id))


# --- шаблон бюджета (/settings → Бюджет) ---

# «Продукты 40000», «Продукты: 100+50+200», «Продукты — 40 000 − 5 000»: сумма — выражение
# из чисел, «+» и «−» (amounts.evaluate).
TEMPLATE_LINE = re.compile(
    r"^(?P<name>.*?[^\s:—–-])\s*[:—–-]?\s+"
    r"(?P<amount>\d[\d \u00a0]*(?:[.,]\d{1,2})?"
    r"(?:\s*[+\-\u2212\u2013]\s*\d[\d \u00a0]*(?:[.,]\d{1,2})?)*)$"
)
CLEAR_WORDS = {"очистить", "очисти", "удалить", "нет", "clear", "delete", "none"}


@dataclass(frozen=True)
class TemplateParse:
    amounts: dict[int, Decimal]  # category_id → сумма
    errors: list[str]  # строки, которые не удалось разобрать
    clear: bool = False


def parse_template(text: str, categories: list[Category]) -> TemplateParse:
    """«Продукты 40000» или «Продукты 100+50+200» по строке на категорию; категории — без учёта
    регистра и эмодзи.
    """
    if text.strip().lower() in CLEAR_WORDS:
        return TemplateParse({}, [], clear=True)
    by_name = {c.name.lower(): c for c in categories}
    amounts: dict[int, Decimal] = {}
    errors: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = TEMPLATE_LINE.match(line)
        name = re.sub(r"^[^\w]+", "", match.group("name")).strip().lower() if match else ""
        category = by_name.get(name)
        if match is None or category is None:
            errors.append(line)
            continue
        value = evaluate_amount(match.group("amount"))
        if value is None or value < 0:
            errors.append(line)
            continue
        amounts[category.id] = value
    return TemplateParse(amounts, errors)


async def replace_template(
    session: AsyncSession, space: Space, amounts: dict[int, Decimal], now: datetime
) -> None:
    """Новый шаблон действует сразу: лимиты открытого периода заменяются им (specs/v2 В3).

    Добавки в бюджет текущего месяца остаются.
    """
    await budgets_repo.replace_defaults(session, space.id, amounts)
    period = await ensure_open_period(session, space, now)
    await budgets_repo.delete_limits(session, period.id)
    await budgets_repo.copy_defaults_to_limits(session, space.id, period.id)


async def template(session: AsyncSession, space: Space) -> list[tuple[Category, Decimal]]:
    defaults = await budgets_repo.list_defaults(session, space.id)
    categories = await categories_repo.list_all(session, space.id)
    return [(c, _dec(defaults[c.id])) for c in categories if c.id in defaults]


# --- закрытие месяца (period_roll) ---


@dataclass(frozen=True)
class RollResult:
    closed: PeriodSummary
    opened: BudgetPeriod
    next_budget: Decimal
    balance: Decimal


async def roll_period(session: AsyncSession, space: Space, now: datetime) -> RollResult | None:
    """Закрывает истёкший открытый период и открывает текущий по шаблону (SPEC 10).

    None — открытый период ещё идёт или уже закрыт другим запуском.
    """
    period = await budgets_repo.get_open_period(session, space.id)
    if period is None or now < period.period_end:
        return None
    key = f"space:{space.id}:{period.period_start.isoformat()}"
    if not await jobs_repo.claim(session, "period_close", key):
        return None
    summary = await period_summary(session, space, period)
    await budgets_repo.close_period(session, space.id, period.id, summary.leftover, now)
    opened = await ensure_open_period(session, space, now, not_before=period.period_end)
    limits = await budgets_repo.limits_by_category(session, space.id, opened.id)
    return RollResult(
        closed=summary,
        opened=opened,
        next_budget=sum((_dec(v) for v in limits.values()), Decimal(0)),
        balance=await balance(session, space.id),
    )


# --- прогноз на конец периода (SPEC 14.1) ---

FORECAST_MIN_DAYS = 3


def forecast_factor(period: BudgetPeriod, tz: str, now: datetime) -> Decimal | None:
    """Во сколько раз вырастут траты к концу периода при текущем темпе: дни периода / прошедшие.

    None — рано (меньше трёх местных дней) или период уже не текущий.
    """
    if not period.period_start <= now < period.period_end:
        return None
    first = timeutil.local_date(period.period_start, tz)
    last = timeutil.local_date(period.period_end - timedelta(seconds=1), tz)
    elapsed = (timeutil.local_date(now, tz) - first).days + 1
    if elapsed < FORECAST_MIN_DAYS:
        return None
    return Decimal((last - first).days + 1) / Decimal(elapsed)
