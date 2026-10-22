"""Карточки и форматирование сумм (SPEC 8.4)."""

from datetime import date, timedelta
from decimal import Decimal

from catcash.db.models import BudgetAllocation, BudgetPeriod, Category, Transaction
from catcash.services import timeutil

NBSP = " "
MONTHS_SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
MONTHS_GENITIVE = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)  # fmt: skip
MONTHS_ACCUSATIVE = (
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
)  # fmt: skip


def amount(value: Decimal) -> str:
    """1 200 · 1 200,50 · −3 200: тысячи через неразрывный пробел, копейки — если не нулевые."""
    sign = "−" if value < 0 else ""
    value = abs(value).quantize(Decimal("0.01"))
    whole, cents = divmod(value, 1)
    text = f"{int(whole):,}".replace(",", NBSP)
    if cents:
        text += "," + f"{cents:.2f}"[2:]
    return sign + text


def money(value: Decimal, currency: str) -> str:
    return f"{amount(value)} {currency}"


def day(value: date, today: date) -> str:
    if value == today:
        return "сегодня"
    if (today - value).days == 1:
        return "вчера"
    label = f"{value.day} {MONTHS_SHORT[value.month - 1]}"
    return label if value.year == today.year else f"{label} {value.year}"


def category_label(category: Category | None) -> str:
    if category is None:
        return ""
    return f"{category.emoji} {category.name}".strip()


def transaction_card(
    tx: Transaction,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    local_day: date,
    today: date,
    extra_balance: Decimal | None = None,
    editor: str | None = None,
) -> str:
    original = money(tx.original_amount, tx.original_currency)
    note = f"«{tx.note}»" if tx.note else None
    if tx.type == "EXPENSE":
        parts = [f"✅ {original}", category_label(category), note, day(local_day, today)]
    else:
        when = day(local_day, today) if local_day != today else None
        parts = [f"💰 Доход {original}", category_label(category), note, when]
    lines = [" · ".join(p for p in parts if p) + f" — {author}"]
    if tx.original_currency != base_currency:
        lines.append(f"   ≈ {money(tx.base_amount, base_currency)}")
    if tx.type == "INCOME" and extra_balance is not None:
        lines.append(f"   Экстра-баланс: {money(extra_balance, base_currency)}")
    if editor:
        lines.append(f"✏ изменил(а) {editor}")
    return "\n".join(lines)


def deleted_card(name: str) -> str:
    return f"🗑 Удалено — {name}"


# --- периоды и бюджет (SPEC 8.5, 8.7, 8.9, 10) ---


def period_month(period: BudgetPeriod, tz: str) -> int:
    """Месяц, которому «принадлежит» период: тот, на который приходится его середина."""
    middle = period.period_start + (period.period_end - period.period_start) / 2
    return timeutil.local_date(middle, tz).month


def period_range(period: BudgetPeriod, tz: str) -> str:
    """«1–31 окт» или «25 сен – 24 окт»."""
    first = timeutil.local_date(period.period_start, tz)
    last = timeutil.local_date(period.period_end - timedelta(seconds=1), tz)
    if first.month == last.month:
        return f"{first.day}–{last.day} {MONTHS_SHORT[last.month - 1]}"
    return (
        f"{first.day} {MONTHS_SHORT[first.month - 1]} – {last.day} {MONTHS_SHORT[last.month - 1]}"
    )


def allocation_card(
    allocation: BudgetAllocation,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    month: int,
    category_budget: Decimal,
    extra_balance: Decimal,
) -> str:
    original = money(allocation.original_amount, allocation.original_currency.strip())
    lines = [
        f"➕ {original} → {category_label(category)} на {MONTHS_ACCUSATIVE[month - 1]} — {author}"
    ]
    if allocation.original_currency.strip() != base_currency:
        lines.append(f"   ≈ {money(allocation.base_amount, base_currency)}")
    lines.append(
        f"   Бюджет категории: {money(category_budget, base_currency)} · "
        f"Экстра-баланс: {money(extra_balance, base_currency)}"
    )
    if extra_balance < 0:
        lines.append("⚠ Экстра-баланс ушёл в минус")
    return "\n".join(lines)


def allocation_deleted(name: str) -> str:
    return f"🗑 Добавка отменена — {name}"


def alert(
    *,
    category: Category,
    threshold: int,
    budget: Decimal,
    spent: Decimal,
    pct: int,
    suggestion: Decimal,
    extra_balance: Decimal,
    base_currency: str,
    forecast: Decimal | None = None,
) -> str:
    if forecast is not None:
        head = (
            f"📈 {category_label(category)}: при текущем темпе к концу месяца выйдет "
            f"~{amount(round_hundreds(forecast))} из {money(budget, base_currency)}."
        )
    else:
        head = (
            f"{category_label(category)}: потрачено {amount(spent)} из "
            f"{money(budget, base_currency)} ({pct}%)."
        )
        head = f"🔴 Лимит превышен: {head}" if threshold >= 100 else f"⚠ {head}"
    hint = (
        f"Можно добавить из экстра-баланса: «+{amount(suggestion)} {category.name.lower()}». "
        f"Экстра-баланс: {money(extra_balance, base_currency)}."
    )
    return f"{head}\n{hint}"


def _pct(part: Decimal, whole: Decimal) -> int:
    return int(part / whole * 100) if whole else 0


def round_hundreds(value: Decimal) -> Decimal:
    return (value / 100).quantize(Decimal(1)) * 100


def budget_report(
    summary,
    *,
    tz: str,
    base_currency: str,
    extra_balance: Decimal,
    forecast_factor: Decimal | None = None,
) -> str:
    """/budget (SPEC 8.9, прогноз — 14.1). summary — services.budgets.PeriodSummary."""
    month = period_month(summary.period, tz)
    title = f"{MONTHS_GENITIVE[month - 1]} ({period_range(summary.period, tz)})"
    total = summary.budget_total
    lines: list[str] = []
    if total > 0:
        lines.append(f"Бюджет {title}: {money(total, base_currency)}")
        for line in summary.lines:
            mark = " ⚠" if line.spent >= line.budget else ""
            if not mark and forecast_factor and line.spent * forecast_factor > line.budget:
                mark = f" 📈 ~{amount(round_hundreds(line.spent * forecast_factor))}"
            lines.append(
                f"{category_label(line.category)}: {amount(line.budget)} · "
                f"{_pct(line.budget, total)}% · потрачено {amount(line.spent)} "
                f"({_pct(line.spent, line.budget)}%){mark}"
            )
        if summary.unbudgeted:
            items = ", ".join(
                f"{category_label(line.category)} {amount(line.spent)}"
                for line in summary.unbudgeted
            )
            lines.append(f"Без лимита: {items}")
        lines.append(
            f"Итого потрачено: {amount(summary.spent_total)} из {money(total, base_currency)}"
        )
    else:
        lines.append(f"Бюджет {title} не задан.")
        for line in summary.unbudgeted:
            lines.append(f"{category_label(line.category)}: {amount(line.spent)}")
        lines.append(f"Итого потрачено: {money(summary.spent_total, base_currency)}")
    if forecast_factor and summary.spent_total > 0:
        projected = round_hundreds(summary.spent_total * forecast_factor)
        lines.append(f"Прогноз на конец месяца: ~{money(projected, base_currency)}")
    lines.append(f"Экстра-баланс: {money(extra_balance, base_currency)}")
    if total <= 0:
        lines.append("Задать бюджет по категориям — /settings → Бюджет.")
    return "\n".join(lines)


def month_summary(roll, *, tz: str, base_currency: str) -> str:
    """Итог месяца в period_roll (SPEC 10). roll — services.budgets.RollResult."""
    closed = roll.closed
    month = MONTHS_GENITIVE[period_month(closed.period, tz) - 1]
    next_month = MONTHS_GENITIVE[period_month(roll.opened, tz) - 1]
    extra = money(roll.extra_balance, base_currency)
    if closed.budget_total > 0:
        lines = [
            f"📊 Итог {month}: потрачено {amount(closed.spent_total)} из "
            f"{money(closed.budget_total, base_currency)}."
        ]
        if closed.leftover >= 0:
            lines.append(
                f"Остаток {money(closed.leftover, base_currency)} ушёл в экстра-баланс → {extra}."
            )
        else:
            lines.append(
                f"Перерасход {money(-closed.leftover, base_currency)} списан с экстра-баланса "
                f"→ {extra}."
            )
    else:
        lines = [
            f"📊 Итог {month}: потрачено {money(closed.spent_total, base_currency)}.",
            f"Экстра-баланс: {extra}.",
        ]
    if roll.next_budget > 0:
        lines.append(f"Бюджет {next_month}: {money(roll.next_budget, base_currency)} (по шаблону).")
    else:
        lines.append(f"Бюджет {next_month} не задан — /settings → Бюджет.")
    return "\n".join(lines)


def budget_template(items: list[tuple[Category, Decimal]], base_currency: str) -> str:
    total = sum((value for _, value in items), Decimal(0))
    if not items:
        return "Шаблон бюджета пока пуст."
    lines = ["Шаблон бюджета (действует со следующего месяца):"]
    for category, value in items:
        lines.append(f"{category_label(category)} {amount(value)} ({_pct(value, total)}%)")
    lines.append(f"Итого: {money(total, base_currency)}")
    return "\n".join(lines)


# --- вопросы и отчёты (SPEC 8.8, 8.9) ---


def period_label(period, today: date) -> str:
    """«за октябрь», «за 21 окт», «с 13 окт по 19 окт». period — services.reports.Period."""
    first, last = period.first_day, period.last_day
    whole_month = (
        first.day == 1 and (last + timedelta(days=1)).day == 1 and first.month == last.month
    )
    month = period.month or (first.month if whole_month else None)
    if month is not None:
        year = (period.last_day if period.month else first).year
        suffix = f" {year}" if year != today.year else ""
        return f"за {MONTHS_ACCUSATIVE[month - 1]}{suffix}"
    if first == last:
        return f"за {day(first, today)}"
    return f"с {day(first, today)} по {day(last, today)}"


def query_answer(
    answer,
    *,
    base_currency: str,
    today: date,
    tz: str,
    authors: dict[int, str],
    categories: dict[int, Category],
) -> str:
    """Ответ на вопрос. answer — services.reports.QueryAnswer."""
    from catcash.services.reports import plural_records

    if answer.count == 0:
        return "За этот период ничего не нашёл"
    if answer.category is not None:
        head = category_label(answer.category)
    else:
        head = "💰 Доходы" if answer.type == "INCOME" else "Расходы"
    if answer.text:
        head += f" («{answer.text}»)"
    if answer.member is not None:
        head += f", {answer.member.first_name},"
    head += f" {period_label(answer.period, today)}"
    if answer.metric == "count":
        return f"{head}: {plural_records(answer.count)}."
    if answer.metric == "sum":
        return f"{head}: {money(answer.total, base_currency)}, {plural_records(answer.count)}."
    lines = [f"{head}: {money(answer.total, base_currency)}, {plural_records(answer.count)}."]
    for tx in answer.rows:
        category = categories.get(tx.category_id) if tx.category_id else None
        parts = [
            day(timeutil.local_date(tx.spent_at, tz), today),
            category_label(category) if category else "💰 доход",
            money(tx.original_amount, tx.original_currency.strip()),
            f"«{tx.note}»" if tx.note else None,
        ]
        lines.append(" · ".join(p for p in parts if p) + f" — {authors.get(tx.user_id, '?')}")
    if answer.count > len(answer.rows):
        lines.append(f"…и ещё {answer.count - len(answer.rows)}")
    return "\n".join(lines)


def _range(period) -> str:
    first, last = period.first_day, period.last_day
    if first == last:
        return f"{first.day} {MONTHS_SHORT[first.month - 1]}"
    if first.month == last.month:
        return f"{first.day}–{last.day} {MONTHS_SHORT[last.month - 1]}"
    return (
        f"{first.day} {MONTHS_SHORT[first.month - 1]} – {last.day} {MONTHS_SHORT[last.month - 1]}"
    )


def report(rep, *, base_currency: str, today: date, title: str = "📊 Отчёт") -> str:
    """/report (SPEC 8.9). rep — services.reports.Report."""
    lines = [f"{title} {period_label(rep.period, today)} ({_range(rep.period)})"]
    lines.append(f"Доходы: {money(rep.income, base_currency)}")
    for category, total in rep.income_by_category:
        lines.append(f"{category_label(category)} — {amount(total)} ({_pct(total, rep.income)}%)")
    lines.append(f"Расходы: {money(rep.expense, base_currency)}")
    before = {c.id: total for c, total in rep.previous.by_category} if rep.previous else {}
    for category, total in rep.by_category:
        change = _change(before.get(category.id), total)
        suffix = f", {change}" if change else ""
        lines.append(
            f"{category_label(category)} — {amount(total)} ({_pct(total, rep.expense)}%{suffix})"
        )
    if rep.by_member:
        members = " · ".join(f"{user.first_name} {amount(total)}" for user, total in rep.by_member)
        lines.append(f"По участникам: {members}")
    sign = "+" if rep.net > 0 else ""
    lines.append(f"Итог: {sign}{money(rep.net, base_currency)}")
    if rep.previous is not None:
        lines.append(_comparison(rep, base_currency))
    return "\n".join(lines)


def _change(before: Decimal | None, now: Decimal) -> str | None:
    """«+12 %» / «−5 %»; None — сравнивать не с чем."""
    if not before:
        return None
    pct = round((now - before) / before * 100)
    return f"{'+' if pct > 0 else '−' if pct < 0 else '±'}{abs(pct)}%"


def _comparison(rep, base_currency: str) -> str:
    """«К прошлому месяцу: расходы +12% (46 600 → 52 200), доходы −5%» (SPEC 14.1)."""
    prev = rep.previous
    days = (rep.period.last_day - rep.period.first_day).days + 1
    if rep.period.month is not None:
        label = "К прошлому месяцу"
    elif days == 7:
        label = "К прошлой неделе"
    else:
        label = f"К предыдущим {days} дн."
    parts = []
    expense = _change(prev.expense, rep.expense)
    if expense:
        parts.append(f"расходы {expense} ({amount(prev.expense)} → {amount(rep.expense)})")
    income = _change(prev.income, rep.income)
    if income:
        parts.append(f"доходы {income}")
    return f"{label}: " + (", ".join(parts) if parts else "без изменений")
