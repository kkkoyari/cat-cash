"""Карточки, отчёты и форматирование сумм (SPEC 8.4). Язык — набор текстов t (SPEC 16).

Карточки, сводки, алерты и ответы на вопросы — HTML-разметка Telegram в стиле «блоки»
(specs/v2 В15): отправляются с parse_mode=HTML, все строки пользователя экранируются (esc).
"""

from datetime import date, timedelta
from decimal import Decimal
from html import escape

from catcash.db.models import BudgetAllocation, BudgetPeriod, Category, Transaction
from catcash.i18n import Texts
from catcash.services import timeutil

HTML = "HTML"  # parse_mode для текстов этого модуля
BAR_WIDTH = 10


def esc(text: str) -> str:
    """Строка пользователя (заметка, имя, категория) внутри HTML-текста."""
    return escape(text, quote=False)


def bold(html: str) -> str:
    return f"<b>{html}</b>"


def bar(part: Decimal, whole: Decimal, width: int = BAR_WIDTH) -> str:
    """Полоска прогресса «▓▓▓▓▓▓▓░░░»; больше 100 % — полная."""
    filled = min(width, round(width * part / whole)) if whole > 0 else 0
    return "▓" * filled + "░" * (width - filled)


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
    """«🛒 Продукты» — простым текстом (кнопки, настройки)."""
    if category is None:
        return ""
    return f"{category.emoji} {category.name}".strip()


def label(category: Category | None) -> str:
    """«🛒 Продукты» для HTML-текста."""
    return esc(category_label(category))


def label_bold(category: Category | None) -> str:
    """«🛒 <b>Продукты</b>» — заголовок блока категории."""
    if category is None:
        return ""
    return f"{esc(category.emoji)} {bold(esc(category.name))}".strip()


def _with_author(line: str, author: str) -> str:
    return f"{line} — {esc(author)}"


def _edited(lines: list[str], editor: str | None, t: Texts) -> str:
    if editor:
        lines.append(t.edited_by(esc(editor)))
    return "\n".join(lines)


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
    """Сумма жирным; вторая строка — дата и автор; остаток категории — с полоской (В11, В15).

    category_status — (бюджет, потрачено) категории в периоде траты.
    """
    original = bold(money(tx.original_amount, tx.original_currency.strip(), t))
    note = f"«{esc(tx.note)}»" if tx.note else None
    head = f"✅ {original}" if tx.type == "EXPENSE" else f"{t.INCOME} {original}"
    lines = [" · ".join(p for p in (head, label(category), note) if p)]
    if tx.original_currency.strip() != base_currency:
        lines.append(f"≈ {money(tx.base_amount, base_currency, t)}")
    lines.append(_with_author(day(local_day, today, t), author))
    if tx.type == "INCOME" and balance is not None:
        lines.append(f"{t.BALANCE}: {bold(money(balance, base_currency, t))}")
    if tx.type == "EXPENSE" and category_status is not None and category_status[0] > 0:
        budget, spent = category_status
        if spent <= budget:
            status = t.category_left(label(category), bold(amount(budget - spent, t)),
                                     amount(budget, t))  # fmt: skip
        else:
            status = t.category_over(label(category), bold(amount(spent - budget, t)),
                                     amount(budget, t)) + " ⚠"  # fmt: skip
        lines += [status, bar(spent, budget)]
    return _edited(lines, editor, t)


def adjustment_card(
    tx: Transaction, t: Texts, *, author: str, balance: Decimal, base_currency: str
) -> str:
    """«⚖ Баланс поправлен: +6 000 RUB — Герман» и текущий баланс (specs/v2 В19)."""
    sign = "+" if tx.direction == "in" else "−"
    change = bold(sign + money(tx.base_amount, base_currency, t))
    return (
        _with_author(t.adjusted(change), author)
        + f"\n{t.BALANCE}: {bold(money(balance, base_currency, t))}"
    )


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
    original = bold(money(tx.original_amount, tx.original_currency.strip(), t))
    fund_label = label(category)
    head = (
        t.saving_out(original, fund_label)
        if tx.direction == "out"
        else t.saving_in(original, fund_label)
    )
    lines = [_with_author(head, author)]
    if tx.original_currency.strip() != base_currency:
        lines.append(f"≈ {money(tx.base_amount, base_currency, t)}")
    if interest is not None:
        lines.append(t.saving_interest(money(interest[0], base_currency, t), label(interest[1])))
    lines.append(t.fund_line(bold(amount(fund, t)), money(balance, base_currency, t)))
    return _edited(lines, editor, t)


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
    original = bold(money(tx.original_amount, tx.original_currency.strip(), t))
    lines = [_with_author(t.transfer(original, label(source), label(target)), author)]
    if tx.original_currency.strip() != base_currency:
        lines.append(f"≈ {money(tx.base_amount, base_currency, t)}")
    lines.append(
        f"{label(source)} {amount(source_fund, t)} · {label(target)} {amount(target_fund, t)}"
    )
    return _edited(lines, editor, t)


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
    code = tx.original_currency.strip()
    original = bold(money(tx.original_amount, code, t))
    name = esc(tx.counterparty or "?")
    if tx.direction == "out":
        head = t.debt_repaid_by_me(original) if owed_before < 0 else t.debt_lent(original)
    else:
        head = t.debt_repaid_to_me(original) if owed_before > 0 else t.debt_borrowed(original)
    lines = [_with_author(f"{head} · {name}", author), debt_status(name, owed_after, code, t)]
    return _edited(lines, editor, t)


def debt_status(name: str, owed: Decimal, code: str, t: Texts) -> str:
    """name — уже экранировано."""
    if owed > 0:
        return t.owes_you(name, bold(money(owed, code, t)))
    if owed < 0:
        return t.you_owe(name, bold(money(-owed, code, t)))
    return t.settled(name)


def debts_text(items: list, t: Texts) -> str:
    """/debts и вопрос «кто мне должен?» (В6). items — repositories.transactions.Debt."""
    mine = [f"{esc(d.counterparty)} — {bold(money(d.owed, d.currency, t))}"
            for d in items if d.owed > 0]  # fmt: skip
    theirs = [f"{esc(d.counterparty)} — {bold(money(-d.owed, d.currency, t))}"
              for d in items if d.owed < 0]  # fmt: skip
    if not mine and not theirs:
        return t.NO_DEBTS
    blocks = []
    if mine:
        blocks.append("\n".join([f"🤝 {bold(t.OWED_TO_YOU)}", *mine]))
    if theirs:
        blocks.append("\n".join([f"🤝 {bold(t.YOU_OWE)}", *theirs]))
    return "\n\n".join(blocks)


def _balance_line(
    balance: Decimal, planned_left: Decimal | None, t: Texts, base_currency: str
) -> str:
    """«💰 Баланс 96 000 RUB — план покрыт ✅»; без бюджета — просто баланс."""
    value = bold(money(balance, base_currency, t))
    if planned_left is None:
        return t.balance_answer(value)
    if balance >= planned_left:
        return t.balance_covered(value)
    return t.balance_short(value, money(planned_left - balance, base_currency, t))


def balance_answer(
    balance: Decimal, planned_left: Decimal | None, t: Texts, *, base_currency: str
) -> str:
    """«какой у меня баланс?» (specs/v2 В20): баланс и, если есть бюджет, покрытие плана."""
    return _balance_line(balance, planned_left, t, base_currency)


def savings_answer(funds: list[tuple[Category, Decimal]], t: Texts, *, base_currency: str) -> str:
    """«покажи накопления» (specs/v2 В20): итог и остаток каждого фонда."""
    if not funds:
        return t.NO_SAVINGS
    total = sum((value for _, value in funds), Decimal(0))
    lines = [t.savings_head(bold(money(total, base_currency, t)))]
    lines += [f"{label(c)} — {amount(value, t)}" for c, value in funds]
    return "\n".join(lines)


def funds_block(funds: list[tuple[Category, Decimal]], t: Texts, base_currency: str) -> str | None:
    """«🏦 Накопления 165 000 RUB» и фонды строкой ниже (В5, В15); None — фондов нет."""
    if not funds:
        return None
    total = sum((value for _, value in funds), Decimal(0))
    items = " · ".join(f"{label(c)} {amount(v, t)}" for c, v in funds)
    return f"{t.savings_head(bold(money(total, base_currency, t)))}\n{items}"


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
    original = bold(money(allocation.original_amount, currency, t))
    lines = [t.allocation_head(original, label(category), month, esc(author))]
    if currency != base_currency:
        lines.append(f"≈ {money(allocation.base_amount, base_currency, t)}")
    lines.append(
        t.allocation_budget(
            bold(money(category_budget, base_currency, t)), money(balance, base_currency, t)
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
    """Алерт 80/100 % или по темпу (SPEC 8.7, 14.1) — с полоской категории."""
    name, limit = label_bold(category), money(budget, base_currency, t)
    if forecast is not None:
        head = t.pace_alert(name, amount(round_hundreds(forecast), t), limit)
        progress = bar(forecast, budget)
    else:
        head = t.limit_alert(name, amount(spent, t), limit, pct, threshold >= 100)
        progress = bar(spent, budget)
    hint = t.alert_hint(
        amount(suggestion, t), esc(category.name.lower()), money(balance, base_currency, t)
    )
    return f"{head}\n{progress}\n{hint}"


def _pct(part: Decimal, whole: Decimal) -> int:
    return int(part / whole * 100) if whole else 0


def round_hundreds(value: Decimal) -> Decimal:
    return (value / 100).quantize(Decimal(1)) * 100


def _header(icon: str, title: str, period: str) -> str:
    """«📊 <b>Бюджет декабря</b> · 1–31 дек»."""
    return f"{icon} {bold(esc(title))} · {period}"


def budget_report(
    summary,
    t: Texts,
    *,
    tz: str,
    base_currency: str,
    balance: Decimal,
    forecast_factor: Decimal | None = None,
    funds: list[tuple[Category, Decimal]] | None = None,
) -> str:
    """/budget (SPEC 8.9, прогноз — 14.1, стиль — specs/v2 В15).

    summary — services.budgets.PeriodSummary. Блоки: итог с полоской, категории (по две
    строки), без лимита, баланс/накопления/прогноз.
    """
    month = period_month(summary.period, tz)
    header = _header("📊", t.budget_title(month), period_range(summary.period, tz, t))
    total = summary.budget_total
    blocks: list[list[str]] = []
    if total > 0:
        spent = bold(amount(summary.spent_total, t))
        blocks.append(
            [
                header,
                t.spent_of(spent, money(total, base_currency, t), _pct(summary.spent_total, total)),
                bar(summary.spent_total, total),
            ]
        )
        lines = []
        for line in summary.lines:
            mark = " ⚠" if line.spent >= line.budget else ""
            if not mark and forecast_factor and line.spent * forecast_factor > line.budget:
                mark = f" 📈 ~{amount(round_hundreds(line.spent * forecast_factor), t)}"
            of = t.of_total(amount(line.spent, t), amount(line.budget, t))
            lines.append(f"{label_bold(line.category)} — {of}{mark}")
            lines.append(f"{bar(line.spent, line.budget)} {_pct(line.spent, line.budget)}%")
        blocks.append(lines)
        if summary.unbudgeted:
            items = " · ".join(
                f"{label(line.category)} {amount(line.spent, t)}" for line in summary.unbudgeted
            )
            blocks.append([t.no_limit(items)])
        footer = [_balance_line(balance, summary.planned_left, t, base_currency)]
    else:
        lines = [header, f"{t.BUDGET_NOT_SET} · " + t.spent_total(
            bold(money(summary.spent_total, base_currency, t)))]  # fmt: skip
        lines += [
            f"{label(line.category)} — {amount(line.spent, t)}" for line in summary.unbudgeted
        ]
        blocks.append(lines)
        footer = [_balance_line(balance, None, t, base_currency)]
    funds_text = funds_block(funds or [], t, base_currency)
    if funds_text:
        footer.append(funds_text)
    if forecast_factor and summary.spent_total > 0:
        projected = round_hundreds(summary.spent_total * forecast_factor)
        footer.append(t.forecast(money(projected, base_currency, t)))
    blocks.append(footer)
    if total <= 0:
        blocks.append([t.SET_BUDGET_HINT])
    return "\n\n".join("\n".join(block) for block in blocks if block)


def month_summary(roll, t: Texts, *, tz: str, base_currency: str) -> str:
    """Итог месяца в period_roll (SPEC 10). roll — services.budgets.RollResult."""
    closed = roll.closed
    month = period_month(closed.period, tz)
    next_month = period_month(roll.opened, tz)
    head = _header("📊", t.summary_title(month), period_range(closed.period, tz, t))
    if closed.budget_total > 0:
        total = closed.budget_total
        lines = [
            head,
            t.spent_of(
                bold(amount(closed.spent_total, t)),
                money(total, base_currency, t),
                _pct(closed.spent_total, total),
            ),
            bar(closed.spent_total, total),
        ]
        if closed.leftover >= 0:
            lines.append(t.summary_leftover(bold(money(closed.leftover, base_currency, t))))
        else:
            lines.append(t.summary_overspend(bold(money(-closed.leftover, base_currency, t))))
    else:
        lines = [head, t.spent_total(bold(money(closed.spent_total, base_currency, t)))]
    footer = [_balance_line(roll.balance, None, t, base_currency)]
    if roll.next_budget > 0:
        footer.append(t.next_budget(next_month, money(roll.next_budget, base_currency, t)))
    else:
        footer.append(t.next_budget_not_set(next_month))
    return "\n".join(lines) + "\n\n" + "\n".join(footer)


def budget_template(items: list[tuple[Category, Decimal]], base_currency: str, t: Texts) -> str:
    """Шаблон бюджета в /settings — простой текст."""
    total = sum((value for _, value in items), Decimal(0))
    if not items:
        return t.TEMPLATE_EMPTY
    lines = [t.TEMPLATE_HEAD]
    for category, value in items:
        lines.append(f"{category_label(category)} {amount(value, t)} ({_pct(value, total)}%)")
    lines.append(t.total(money(total, base_currency, t)))
    return "\n".join(lines)


def budget_suggestion(items: list[tuple[Category, Decimal]], base_currency: str, t: Texts) -> str:
    """Бюджет по фактическим тратам (specs/v2 В12) — HTML: приходит вместе с /budget и итогом."""
    total = sum((value for _, value in items), Decimal(0))
    lines = [bold(esc(t.BUDGET_SUGGEST_HEAD))]
    lines += [f"{label(category)} ≈ {amount(value, t)}" for category, value in items]
    lines += [t.total(bold(money(total, base_currency, t))), "", esc(t.BUDGET_SUGGEST_ASK)]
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
    """Ответ на вопрос (SPEC 8.8). answer — services.reports.QueryAnswer."""
    if answer.count == 0:
        return t.NOTHING_FOUND
    if answer.category is not None:
        head = label(answer.category)
    else:
        head = t.INCOMES if answer.type == "INCOME" else t.EXPENSES
    if answer.text:
        head += f" («{esc(answer.text)}»)"
    if answer.member is not None:
        head += f", {esc(answer.member.first_name)},"
    head += f" {period_label(answer.period, today, t)}"
    records = t.plural_records(answer.count)
    if answer.metric == "count":
        return f"{head}: {bold(records)}."
    total = bold(money(answer.total, base_currency, t))
    if answer.metric == "sum":
        return f"{head}: {total}, {records}."
    lines = [f"{head}: {total}, {records}.", ""]
    for tx in answer.rows:
        category = categories.get(tx.category_id) if tx.category_id else None
        parts = [
            day(timeutil.local_date(tx.spent_at, tz), today, t),
            label(category) if category else t.INCOME_ROW,
            bold(money(tx.original_amount, tx.original_currency.strip(), t)),
            f"«{esc(tx.note)}»" if tx.note else None,
        ]
        lines.append(
            "• " + " · ".join(p for p in parts if p) + f" — {esc(authors.get(tx.user_id, '?'))}"
        )
    if answer.count > len(answer.rows):
        lines.append(t.and_more(answer.count - len(answer.rows)))
    return "\n".join(lines)


def report(
    rep,
    t: Texts,
    *,
    base_currency: str,
    today: date,
    title: str | None = None,
    funds: list[tuple[Category, Decimal]] | None = None,
) -> str:
    """/report (SPEC 8.9, стиль — specs/v2 В15). rep — services.reports.Report."""
    head = f"{title or t.REPORT_TITLE} {period_label(rep.period, today, t)}"
    blocks = [[f"{bold(esc(head))} · {t.date_range(rep.period.first_day, rep.period.last_day)}"]]
    incomes = [bold(t.incomes_line(money(rep.income, base_currency, t)))]
    incomes += [
        f"{label(category)} — {amount(total, t)} ({_pct(total, rep.income)}%)"
        for category, total in rep.income_by_category
    ]
    blocks.append(incomes)
    expenses = [bold(t.expenses_line(money(rep.expense, base_currency, t)))]
    before = {c.id: total for c, total in rep.previous.by_category} if rep.previous else {}
    for category, total in rep.by_category:
        change = _change(before.get(category.id), total)
        suffix = f", {change}" if change else ""
        expenses.append(
            f"{label(category)} — {amount(total, t)} ({_pct(total, rep.expense)}%{suffix})"
        )
    blocks.append(expenses)
    if rep.by_member:
        blocks.append(
            [bold(t.BY_MEMBERS)]
            + [f"👤 {esc(user.first_name)} — {amount(total, t)}" for user, total in rep.by_member]
        )
    sign = "+" if rep.net > 0 else ""
    mark = " ✅" if rep.net > 0 else ""
    footer = [t.net_line(bold(f"{sign}{money(rep.net, base_currency, t)}")) + mark]
    if rep.previous is not None:
        footer.append(_comparison(rep, t))
    funds_text = funds_block(funds or [], t, base_currency)
    if funds_text:
        footer.append(funds_text)
    blocks.append(footer)
    return "\n\n".join("\n".join(block) for block in blocks)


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
        label_ = t.VS_MONTH
    elif days == 7:
        label_ = t.VS_WEEK
    else:
        label_ = t.vs_days(days)
    parts = []
    expense = _change(prev.expense, rep.expense)
    if expense:
        parts.append(t.expenses_change(expense, amount(prev.expense, t), amount(rep.expense, t)))
    income = _change(prev.income, rep.income)
    if income:
        parts.append(t.incomes_change(income))
    return f"{label_}: " + (", ".join(parts) if parts else t.NO_CHANGE)
