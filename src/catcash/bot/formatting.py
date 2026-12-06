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
    balance: Decimal | None = None,
    editor: str | None = None,
    category_status: tuple[Decimal, Decimal] | None = None,
) -> str:
    """category_status — (бюджет, потрачено) категории в периоде траты (specs/v2 В11)."""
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
    if tx.type == "INCOME" and balance is not None:
        lines.append(f"   {t.BALANCE}: {money(balance, base_currency, t)}")
    if tx.type == "EXPENSE" and category_status is not None and category_status[0] > 0:
        budget, spent = category_status
        label = category_label(category)
        if spent <= budget:
            lines.append(
                "   " + t.category_left(label, amount(budget - spent, t), amount(budget, t))
            )
        else:
            lines.append(
                "   " + t.category_over(label, amount(spent - budget, t), amount(budget, t))
            )
    if editor:
        lines.append(t.edited_by(editor))
    return "\n".join(lines)


def adjustment_card(
    tx: Transaction, t: Texts, *, author: str, balance: Decimal, base_currency: str
) -> str:
    """«⚖ Баланс поправлен: +6 000 RUB — Герман» и текущий баланс (specs/v2 В19)."""
    sign = "+" if tx.direction == "in" else "−"
    change = sign + money(tx.base_amount, base_currency, t)
    return f"{t.adjusted(change)} — {author}\n   {t.BALANCE}: {money(balance, base_currency, t)}"


def saving_card(
    tx: Transaction,
    t: Texts,
    *,
    category: Category | None,
    author: str,
    base_currency: str,
    fund: Decimal,
    balance: Decimal,
    interest: tuple[Decimal, Category | None] | None = None,
    editor: str | None = None,
) -> str:
    """«🏦 10 000 RUB → 🛟 Подушка безопасности — Герман» + остаток фонда и баланс (В5)."""
    original = money(tx.original_amount, tx.original_currency, t)
    label = category_label(category)
    head = t.saving_out(original, label) if tx.direction == "out" else t.saving_in(original, label)
    lines = [f"{head} — {author}"]
    if tx.original_currency != base_currency:
        lines.append(f"   ≈ {money(tx.base_amount, base_currency, t)}")
    if interest is not None:
        lines.append("   " + t.saving_interest(money(interest[0], base_currency, t),
                                               category_label(interest[1])))  # fmt: skip
    lines.append("   " + t.fund_line(amount(fund, t), money(balance, base_currency, t)))
    if editor:
        lines.append(t.edited_by(editor))
    return "\n".join(lines)


def transfer_card(
    tx: Transaction,
    t: Texts,
    *,
    source: Category | None,
    target: Category | None,
    author: str,
    base_currency: str,
    source_fund: Decimal,
    target_fund: Decimal,
    editor: str | None = None,
) -> str:
    """«🔁 200 USD: 🏦 Накопления → 🛟 Подушка — Ri» + остатки обоих фондов (specs/v2 В21)."""
    original = money(tx.original_amount, tx.original_currency, t)
    lines = [f"{t.transfer(original, category_label(source), category_label(target))} — {author}"]
    if tx.original_currency.strip() != base_currency:
        lines.append(f"   ≈ {money(tx.base_amount, base_currency, t)}")
    lines.append(
        f"   {category_label(source)} {amount(source_fund, t)}"
        f" · {category_label(target)} {amount(target_fund, t)}"
    )
    if editor:
        lines.append(t.edited_by(editor))
    return "\n".join(lines)


def debt_card(
    tx: Transaction,
    t: Texts,
    *,
    author: str,
    owed_before: Decimal,
    owed_after: Decimal,
    editor: str | None = None,
) -> str:
    """Текст по долгу до записи: дали / вернули мне / взяли / вернули сами (В6)."""
    original = money(tx.original_amount, tx.original_currency, t)
    name = tx.counterparty or "?"
    if tx.direction == "out":
        head = t.debt_repaid_by_me(original) if owed_before < 0 else t.debt_lent(original)
    else:
        head = t.debt_repaid_to_me(original) if owed_before > 0 else t.debt_borrowed(original)
    lines = [
        f"{head} · {name} — {author}",
        "   " + debt_status(name, owed_after, tx.original_currency, t),
    ]
    if editor:
        lines.append(t.edited_by(editor))
    return "\n".join(lines)


def debt_status(name: str, owed: Decimal, code: str, t: Texts) -> str:
    if owed > 0:
        return t.owes_you(name, money(owed, code, t))
    if owed < 0:
        return t.you_owe(name, money(-owed, code, t))
    return t.settled(name)


def debts_text(items: list, t: Texts) -> str:
    """/debts и вопрос «кто мне должен?» (В6). items — repositories.transactions.Debt."""
    mine = [f"{d.counterparty} {money(d.owed, d.currency, t)}" for d in items if d.owed > 0]
    theirs = [f"{d.counterparty} {money(-d.owed, d.currency, t)}" for d in items if d.owed < 0]
    if not mine and not theirs:
        return t.NO_DEBTS
    lines = []
    if mine:
        lines.append(t.owed_to_you(", ".join(mine)))
    if theirs:
        lines.append(t.you_owe_list(", ".join(theirs)))
    return "\n".join(lines)


def balance_answer(
    balance: Decimal, planned_left: Decimal | None, t: Texts, *, base_currency: str
) -> str:
    """«какой у меня баланс?» (specs/v2 В20): баланс и, если есть бюджет, покрытие плана."""
    lines = [t.balance_answer(money(balance, base_currency, t))]
    if planned_left is not None:
        cover = balance - planned_left
        if cover >= 0:
            lines.append(t.coverage_ok(money(planned_left, base_currency, t)))
        else:
            lines.append(t.coverage_short(money(-cover, base_currency, t)))
    return "\n".join(lines)


def savings_answer(funds: list[tuple[Category, Decimal]], t: Texts, *, base_currency: str) -> str:
    """«покажи накопления» (specs/v2 В20): итог и остаток каждого фонда."""
    if not funds:
        return t.NO_SAVINGS
    total = sum((value for _, value in funds), Decimal(0))
    lines = [t.savings_total(money(total, base_currency, t))]
    lines += [f"{category_label(c)} — {amount(value, t)}" for c, value in funds]
    return "\n".join(lines)


def funds_line(funds: list[tuple[Category, Decimal]], t: Texts) -> str | None:
    """«Накопления: 🛟 Подушка 120 000 · 📈 Инвестиции 45 000» (В5); None — фондов нет."""
    if not funds:
        return None
    return t.funds(" · ".join(f"{category_label(c)} {amount(v, t)}" for c, v in funds))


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
    balance: Decimal,
    shortfall: Decimal = Decimal(0),
) -> str:
    """shortfall — на сколько оставшийся план открытого периода больше баланса (specs/v2 В4)."""
    currency = allocation.original_currency.strip()
    original = money(allocation.original_amount, currency, t)
    lines = [t.allocation_head(original, category_label(category), month, author)]
    if currency != base_currency:
        lines.append(f"   ≈ {money(allocation.base_amount, base_currency, t)}")
    lines.append(
        t.allocation_budget(
            money(category_budget, base_currency, t), money(balance, base_currency, t)
        )
    )
    if shortfall > 0:
        lines.append(t.budget_over_balance(money(shortfall, base_currency, t)))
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
    balance: Decimal,
    base_currency: str,
    forecast: Decimal | None = None,
) -> str:
    label, limit = category_label(category), money(budget, base_currency, t)
    if forecast is not None:
        head = t.pace_alert(label, amount(round_hundreds(forecast), t), limit)
    else:
        head = t.limit_alert(label, amount(spent, t), limit, pct, threshold >= 100)
    hint = t.alert_hint(
        amount(suggestion, t), category.name.lower(), money(balance, base_currency, t)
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
    balance: Decimal,
    forecast_factor: Decimal | None = None,
) -> str:
    """/budget (SPEC 8.9, прогноз — 14.1). summary — services.budgets.PeriodSummary."""
    month = period_month(summary.period, tz)
    period = period_range(summary.period, tz, t)
    total = summary.budget_total
    lines: list[str] = []
    if total > 0:
        lines.append(
            t.budget_head(
                month, period, money(total, base_currency, t), money(balance, base_currency, t)
            )
        )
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
        planned, cover = summary.planned_left, balance - summary.planned_left
        if cover >= 0:
            lines.append(t.coverage_ok(money(planned, base_currency, t)))
        else:
            lines.append(t.coverage_short(money(-cover, base_currency, t)))
    else:
        lines.append(t.budget_not_set(month, period))
        for line in summary.unbudgeted:
            lines.append(f"{category_label(line.category)}: {amount(line.spent, t)}")
        lines.append(t.spent_total(money(summary.spent_total, base_currency, t)))
    if forecast_factor and summary.spent_total > 0:
        projected = round_hundreds(summary.spent_total * forecast_factor)
        lines.append(t.forecast(money(projected, base_currency, t)))
    if total <= 0:
        lines.append(t.balance(money(balance, base_currency, t)))
        lines.append(t.SET_BUDGET_HINT)
    return "\n".join(lines)


def month_summary(roll, t: Texts, *, tz: str, base_currency: str) -> str:
    """Итог месяца в period_roll (SPEC 10). roll — services.budgets.RollResult."""
    closed = roll.closed
    month = period_month(closed.period, tz)
    next_month = period_month(roll.opened, tz)
    balance = t.balance(money(roll.balance, base_currency, t)) + "."
    if closed.budget_total > 0:
        lines = [
            t.summary_head(
                month,
                amount(closed.spent_total, t),
                money(closed.budget_total, base_currency, t),
            )
        ]
        if closed.leftover >= 0:
            lines.append(t.summary_leftover(money(closed.leftover, base_currency, t)))
        else:
            lines.append(t.summary_overspend(money(-closed.leftover, base_currency, t)))
        lines.append(balance)
    else:
        lines = [
            t.summary_head_no_budget(month, money(closed.spent_total, base_currency, t)),
            balance,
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


def budget_suggestion(items: list[tuple[Category, Decimal]], base_currency: str, t: Texts) -> str:
    """Бюджет по фактическим тратам (specs/v2 В12)."""
    total = sum((value for _, value in items), Decimal(0))
    lines = [t.BUDGET_SUGGEST_HEAD]
    lines += [f"{category_label(category)} ≈ {amount(value, t)}" for category, value in items]
    lines += [t.total(money(total, base_currency, t)), "", t.BUDGET_SUGGEST_ASK]
    return "\n".join(lines)


def template_lines(items: list[tuple[Category, Decimal]]) -> str:
    """Шаблон текстом для ввода в /settings: «Продукты 31000» по строке."""
    return "\n".join(f"{category.name} {value.normalize():f}" for category, value in items)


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
