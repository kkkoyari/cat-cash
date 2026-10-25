"""Карточки, отчёты и форматирование сумм (SPEC 8.4). Язык — набор текстов t (SPEC 16)."""

from datetime import date, timedelta
from decimal import Decimal

from catcash.db.models import BudgetAllocation, BudgetPeriod, Category, Transaction
from catcash.i18n import Texts
from catcash.services import timeutil


def amount(value: Decimal, t: Texts) -> str:
    """1 200 · 1 200,50 · −3 200 (ru), 1,200.50 (en): копейки — если не нулевые."""
    sign = "−" if value < 0 else ""
    value = abs(value).quantize(Decimal("0.01"))
    whole, cents = divmod(value, 1)
    text = f"{int(whole):,}".replace(",", t.THOUSANDS_SEP)
    if cents:
        text += t.DECIMAL_SEP + f"{cents:.2f}"[2:]
    return sign + text


def money(value: Decimal, currency: str, t: Texts) -> str:
    return f"{amount(value, t)} {currency}"


def day(value: date, today: date, t: Texts) -> str:
    if value == today:
        return t.TODAY
    if (today - value).days == 1:
        return t.YESTERDAY
    label = t.date_short(value)
    return label if value.year == today.year else f"{label} {value.year}"


def category_label(category: Category | None) -> str:
    if category is None:
        return ""
    return f"{category.emoji} {category.name}".strip()


def transaction_card(
    tx: Transaction,
    t: Texts,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    local_day: date,
    today: date,
    extra_balance: Decimal | None = None,
    editor: str | None = None,
) -> str:
    original = money(tx.original_amount, tx.original_currency, t)
    note = f"«{tx.note}»" if tx.note else None
    if tx.type == "EXPENSE":
        parts = [f"✅ {original}", category_label(category), note, day(local_day, today, t)]
    else:
        when = day(local_day, today, t) if local_day != today else None
        parts = [f"{t.INCOME} {original}", category_label(category), note, when]
    lines = [" · ".join(p for p in parts if p) + f" — {author}"]
    if tx.original_currency != base_currency:
        lines.append(f"   ≈ {money(tx.base_amount, base_currency, t)}")
    if tx.type == "INCOME" and extra_balance is not None:
        lines.append(f"   {t.EXTRA_BALANCE}: {money(extra_balance, base_currency, t)}")
    if editor:
        lines.append(t.edited_by(editor))
    return "\n".join(lines)


# --- периоды и бюджет (SPEC 8.5, 8.7, 8.9, 10) ---


def period_month(period: BudgetPeriod, tz: str) -> int:
    """Месяц, которому «принадлежит» период: тот, на который приходится его середина."""
    middle = period.period_start + (period.period_end - period.period_start) / 2
    return timeutil.local_date(middle, tz).month


def period_range(period: BudgetPeriod, tz: str, t: Texts) -> str:
    """«1–31 окт» или «25 сен – 24 окт»."""
    first = timeutil.local_date(period.period_start, tz)
    last = timeutil.local_date(period.period_end - timedelta(seconds=1), tz)
    return t.date_range(first, last)


def allocation_card(
    allocation: BudgetAllocation,
    t: Texts,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    month: int,
    category_budget: Decimal,
    extra_balance: Decimal,
) -> str:
    currency = allocation.original_currency.strip()
    original = money(allocation.original_amount, currency, t)
    lines = [t.allocation_head(original, category_label(category), month, author)]
    if currency != base_currency:
        lines.append(f"   ≈ {money(allocation.base_amount, base_currency, t)}")
    lines.append(
        t.allocation_budget(
            money(category_budget, base_currency, t), money(extra_balance, base_currency, t)
        )
    )
    if extra_balance < 0:
        lines.append(t.EXTRA_NEGATIVE)
    return "\n".join(lines)


def alert(
    t: Texts,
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
    label, limit = category_label(category), money(budget, base_currency, t)
    if forecast is not None:
        head = t.pace_alert(label, amount(round_hundreds(forecast), t), limit)
    else:
        head = t.limit_alert(label, amount(spent, t), limit, pct, threshold >= 100)
    hint = t.alert_hint(
        amount(suggestion, t), category.name.lower(), money(extra_balance, base_currency, t)
    )
    return f"{head}\n{hint}"


def _pct(part: Decimal, whole: Decimal) -> int:
    return int(part / whole * 100) if whole else 0


def round_hundreds(value: Decimal) -> Decimal:
    return (value / 100).quantize(Decimal(1)) * 100


def budget_report(
    summary,
    t: Texts,
    *,
    tz: str,
    base_currency: str,
    extra_balance: Decimal,
    forecast_factor: Decimal | None = None,
) -> str:
    """/budget (SPEC 8.9, прогноз — 14.1). summary — services.budgets.PeriodSummary."""
    month = period_month(summary.period, tz)
    period = period_range(summary.period, tz, t)
    total = summary.budget_total
    lines: list[str] = []
    if total > 0:
        lines.append(t.budget_head(month, period, money(total, base_currency, t)))
        for line in summary.lines:
            mark = " ⚠" if line.spent >= line.budget else ""
            if not mark and forecast_factor and line.spent * forecast_factor > line.budget:
                mark = f" 📈 ~{amount(round_hundreds(line.spent * forecast_factor), t)}"
            lines.append(
                t.budget_line(
                    category_label(line.category),
                    amount(line.budget, t),
                    _pct(line.budget, total),
                    amount(line.spent, t),
                    _pct(line.spent, line.budget),
                    mark,
                )
            )
        if summary.unbudgeted:
            items = ", ".join(
                f"{category_label(line.category)} {amount(line.spent, t)}"
                for line in summary.unbudgeted
            )
            lines.append(t.no_limit(items))
        lines.append(t.spent_of(amount(summary.spent_total, t), money(total, base_currency, t)))
    else:
        lines.append(t.budget_not_set(month, period))
        for line in summary.unbudgeted:
            lines.append(f"{category_label(line.category)}: {amount(line.spent, t)}")
        lines.append(t.spent_total(money(summary.spent_total, base_currency, t)))
    if forecast_factor and summary.spent_total > 0:
        projected = round_hundreds(summary.spent_total * forecast_factor)
        lines.append(t.forecast(money(projected, base_currency, t)))
    lines.append(t.extra_balance(money(extra_balance, base_currency, t)))
    if total <= 0:
        lines.append(t.SET_BUDGET_HINT)
    return "\n".join(lines)


def month_summary(roll, t: Texts, *, tz: str, base_currency: str) -> str:
    """Итог месяца в period_roll (SPEC 10). roll — services.budgets.RollResult."""
    closed = roll.closed
    month = period_month(closed.period, tz)
    next_month = period_month(roll.opened, tz)
    extra = money(roll.extra_balance, base_currency, t)
    if closed.budget_total > 0:
        lines = [
            t.summary_head(
                month,
                amount(closed.spent_total, t),
                money(closed.budget_total, base_currency, t),
            )
        ]
        if closed.leftover >= 0:
            lines.append(t.summary_leftover(money(closed.leftover, base_currency, t), extra))
        else:
            lines.append(t.summary_overspend(money(-closed.leftover, base_currency, t), extra))
    else:
        lines = [
            t.summary_head_no_budget(month, money(closed.spent_total, base_currency, t)),
            t.extra_balance(extra) + ".",
        ]
    if roll.next_budget > 0:
        lines.append(t.next_budget(next_month, money(roll.next_budget, base_currency, t)))
    else:
        lines.append(t.next_budget_not_set(next_month))
    return "\n".join(lines)


def budget_template(items: list[tuple[Category, Decimal]], base_currency: str, t: Texts) -> str:
    total = sum((value for _, value in items), Decimal(0))
    if not items:
        return t.TEMPLATE_EMPTY
    lines = [t.TEMPLATE_HEAD]
    for category, value in items:
        lines.append(f"{category_label(category)} {amount(value, t)} ({_pct(value, total)}%)")
    lines.append(t.total(money(total, base_currency, t)))
    return "\n".join(lines)


# --- вопросы и отчёты (SPEC 8.8, 8.9) ---


def period_label(period, today: date, t: Texts) -> str:
    """«за октябрь», «за 21 окт», «с 13 окт по 19 окт». period — services.reports.Period."""
    first, last = period.first_day, period.last_day
    whole_month = (
        first.day == 1 and (last + timedelta(days=1)).day == 1 and first.month == last.month
    )
    month = period.month or (first.month if whole_month else None)
    if month is not None:
        year = (period.last_day if period.month else first).year
        return t.for_month(month, f" {year}" if year != today.year else "")
    if first == last:
        return t.for_day(day(first, today, t))
    return t.between(day(first, today, t), day(last, today, t))


def query_answer(
    answer,
    t: Texts,
    *,
    base_currency: str,
    today: date,
    tz: str,
    authors: dict[int, str],
    categories: dict[int, Category],
) -> str:
    """Ответ на вопрос. answer — services.reports.QueryAnswer."""
    if answer.count == 0:
        return t.NOTHING_FOUND
    if answer.category is not None:
        head = category_label(answer.category)
    else:
        head = t.INCOMES if answer.type == "INCOME" else t.EXPENSES
    if answer.text:
        head += f" («{answer.text}»)"
    if answer.member is not None:
        head += f", {answer.member.first_name},"
    head += f" {period_label(answer.period, today, t)}"
    records = t.plural_records(answer.count)
    if answer.metric == "count":
        return f"{head}: {records}."
    if answer.metric == "sum":
        return f"{head}: {money(answer.total, base_currency, t)}, {records}."
    lines = [f"{head}: {money(answer.total, base_currency, t)}, {records}."]
    for tx in answer.rows:
        category = categories.get(tx.category_id) if tx.category_id else None
        parts = [
            day(timeutil.local_date(tx.spent_at, tz), today, t),
            category_label(category) if category else t.INCOME_ROW,
            money(tx.original_amount, tx.original_currency.strip(), t),
            f"«{tx.note}»" if tx.note else None,
        ]
        lines.append(" · ".join(p for p in parts if p) + f" — {authors.get(tx.user_id, '?')}")
    if answer.count > len(answer.rows):
        lines.append(t.and_more(answer.count - len(answer.rows)))
    return "\n".join(lines)


def report(rep, t: Texts, *, base_currency: str, today: date, title: str | None = None) -> str:
    """/report (SPEC 8.9). rep — services.reports.Report."""
    head = f"{title or t.REPORT_TITLE} {period_label(rep.period, today, t)}"
    lines = [f"{head} ({t.date_range(rep.period.first_day, rep.period.last_day)})"]
    lines.append(t.incomes_line(money(rep.income, base_currency, t)))
    for category, total in rep.income_by_category:
        lines.append(
            f"{category_label(category)} — {amount(total, t)} ({_pct(total, rep.income)}%)"
        )
    lines.append(t.expenses_line(money(rep.expense, base_currency, t)))
    before = {c.id: total for c, total in rep.previous.by_category} if rep.previous else {}
    for category, total in rep.by_category:
        change = _change(before.get(category.id), total)
        suffix = f", {change}" if change else ""
        lines.append(
            f"{category_label(category)} — {amount(total, t)} ({_pct(total, rep.expense)}%{suffix})"
        )
    if rep.by_member:
        members = " · ".join(
            f"{user.first_name} {amount(total, t)}" for user, total in rep.by_member
        )
        lines.append(t.by_members(members))
    sign = "+" if rep.net > 0 else ""
    lines.append(t.net_line(f"{sign}{money(rep.net, base_currency, t)}"))
    if rep.previous is not None:
        lines.append(_comparison(rep, t))
    return "\n".join(lines)


def _change(before: Decimal | None, now: Decimal) -> str | None:
    """«+12 %» / «−5 %»; None — сравнивать не с чем."""
    if not before:
        return None
    pct = round((now - before) / before * 100)
    return f"{'+' if pct > 0 else '−' if pct < 0 else '±'}{abs(pct)}%"


def _comparison(rep, t: Texts) -> str:
    """«К прошлому месяцу: расходы +12% (46 600 → 52 200), доходы −5%» (SPEC 14.1)."""
    prev = rep.previous
    days = (rep.period.last_day - rep.period.first_day).days + 1
    if rep.period.month is not None:
        label = t.VS_MONTH
    elif days == 7:
        label = t.VS_WEEK
    else:
        label = t.vs_days(days)
    parts = []
    expense = _change(prev.expense, rep.expense)
    if expense:
        parts.append(t.expenses_change(expense, amount(prev.expense, t), amount(rep.expense, t)))
    income = _change(prev.income, rep.income)
    if income:
        parts.append(t.incomes_change(income))
    return f"{label}: " + (", ".join(parts) if parts else t.NO_CHANGE)
