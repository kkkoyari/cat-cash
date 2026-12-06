"""English bot texts. Same names as ru.py (checked by tests/unit/test_i18n.py)."""

from datetime import date

CODE = "en"
NAME = "🇬🇧 English"

# --- numbers and dates ---
THOUSANDS_SEP = ","
DECIMAL_SEP = "."
MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHS_GENITIVE = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
MONTHS_NOMINATIVE = MONTHS_GENITIVE
TODAY = "today"
YESTERDAY = "yesterday"


def date_short(value: date) -> str:
    return f"{MONTHS_SHORT[value.month - 1]} {value.day}"


def date_range(first: date, last: date) -> str:
    """«Oct 1–31» or «Sep 25 – Oct 24»."""
    if first == last:
        return date_short(first)
    if first.month == last.month:
        return f"{MONTHS_SHORT[last.month - 1]} {first.day}–{last.day}"
    return f"{date_short(first)} – {date_short(last)}"


def date_full(value: date) -> str:
    return f"{date_short(value)}, {value.year}"


def plural_records(n: int) -> str:
    return f"{n} record" if n == 1 else f"{n} records"


# --- starter lists (SPEC 6, 16) ---
PERSONAL_SPACE_NAME = "Personal"
FAMILY_SPACE_NAME = "Family"
CATEGORY_NAMES = {
    "groceries": "Groceries",
    "cafes": "Cafes & restaurants",
    "home": "Home",
    "transport": "Transport",
    "health": "Health",
    "entertainment": "Entertainment",
    "subscriptions": "Subscriptions",
    "gifts": "Gifts",
    "other": "Other",
    "salary": "Salary",
    "side_jobs": "Side jobs",
    "refunds": "Refunds",
    "interest": "Interest & cashback",
    "other_income": "Other income",
    "cushion": "Emergency fund",
    "savings": "Savings",
    "investments": "Investments",
    # catalog (specs/v2 В9)
    "pets": "Pets",
    "kids": "Kids",
    "education": "Education",
    "clothes": "Clothes",
    "beauty": "Beauty",
    "sport": "Sports",
    "travel": "Travel",
    "telecom": "Phone and internet",
    "utilities": "Utilities",
    "rent": "Rent",
    "car": "Car",
    "electronics": "Electronics",
    "hobby": "Hobbies",
    "charity": "Charity",
    "taxes": "Taxes and fees",
    "loans": "Loans",
    "alcohol": "Alcohol",
    "tobacco": "Tobacco",
    "insurance": "Insurance",
    "courses": "Courses",
}

# --- help and onboarding ---
RECORD_EXAMPLES = (
    "Just send me a message:\n"
    "• taxi 12\n"
    "• groceries 34 yesterday\n"
    "• 50 lari khinkali\n"
    "• +5000 salary — income\n"
    "• +200 groceries — raise a category budget for this month\n"
    "• how much did we spend on taxis in September?"
)

HELP = (
    f"{RECORD_EXAMPLES}\n\n"
    "Every record can be fixed or deleted with the buttons under my reply.\n\n"
    "Commands:\n"
    "/budget — this month's budget\n"
    "/report — report for a period\n"
    "/last — recent records\n"
    "/family — family budget (in private chat)\n"
    "/export — CSV export\n"
    "/currency — default input currency\n"
    "/settings — currency, time zone, budget, categories\n"
    "/lang — language: English or Russian\n"
    "/set_topic — in a group with topics: keep records in this topic"
)

START_AGAIN = f"Your personal budget is all set.\n\n{HELP}"


def onboarding_confirm(currency: str, tz: str, offset: str) -> str:
    return (
        "Hi! I'm CatCash 🐱 — I'll help you keep track of money.\n\n"
        f"Currency: {currency}\nTime zone: {tz} ({offset})\n\nAll correct?"
    )


BTN_ALL_RIGHT = "✅ All correct"
BTN_CHANGE_CURRENCY = "💱 Currency"
BTN_CHANGE_TIMEZONE = "🕒 Time zone"
ASK_CURRENCY = "Choose the currency of your personal budget:"
CURRENCY_OTHER = "Other"
ASK_CURRENCY_CODE = "Send me a three-letter currency code, e.g. KZT."
BAD_CURRENCY_CODE = "That doesn't look like a currency code. I need three Latin letters, e.g. KZT."
CURRENCY_LOCKED = "The currency can't be changed here anymore — use /settings."


CHOOSE_TIMEZONE = "Choose your time zone:"
SEND_LOCATION_HINT = "Or send your location — I'll figure out the time zone from it."
SEND_LOCATION = "📍 Send location"
LOCATION_UNKNOWN = "Couldn't get a time zone from that location. Please pick one from the list."


def onboarding_summary(currency: str, tz: str, offset: str) -> str:
    return f"Currency: {currency} · Time zone: {tz} ({offset}) ✅"


ONBOARDING_DONE = (
    "All set! Send your first expense right now — e.g. «coffee 3». A voice note works too 🎤"
)
FIRST_RECORD_TIPS = (
    "First record saved 🎉 What else I can do:\n"
    "• +5000 salary — income\n"
    "• a voice message — also a record\n"
    "• «how much did I spend on cafes this month?» — a question\n"
    "• /budget — this month's budget, /settings — category limits\n"
    "Fix or delete a record with the buttons under it."
)


def group_confirm(currency: str, tz: str, offset: str) -> str:
    """Group onboarding (specs/v2 В22): guessed from whoever added the bot, buttons change it."""
    return (
        "Hi! I'm CatCash 🐱 — I keep this chat's shared budget.\n\n"
        f"Currency: {currency}\nTime zone: {tz} ({offset})\n\nAll correct?"
    )


GROUP_DONE = (
    "Done! Send expenses right here — «taxi 12», «groceries 34 yesterday» — or as voice notes 🎤\n"
    "Send your first expense right now! Settings — /settings."
)

# --- language (SPEC 16) ---
SWITCH_LANGUAGE = "🇷🇺 Переключить на русский"  # button to the other language, in that language
CHOOSE_LANGUAGE = "Choose a language:"
LANGUAGE_SET = "Done — I speak English now 🐱"
LANGUAGE_CATEGORIES_RENAMED = "I renamed the starter categories too."
BTN_LANGUAGE = "🌐 Language"

# the bottom keyboard is gone — hide it for those who still have it (SPEC 16)
KEYBOARD_REMOVED = "🐱 I removed the bottom buttons — all commands are in the «/» menu now."

# Telegram command menu (set_my_commands)
COMMANDS_PRIVATE = (
    ("budget", "This month's budget"),
    ("balance", "Reconcile the balance"),
    ("debts", "Who owes whom"),
    ("report", "Report for a period"),
    ("last", "Recent records"),
    ("family", "Family budget"),
    ("export", "CSV export"),
    ("currency", "Default input currency"),
    ("settings", "Settings"),
    ("lang", "Language"),
    ("help", "How to use"),
)
COMMANDS_GROUP = (
    ("budget", "This month's budget"),
    ("balance", "Reconcile the balance"),
    ("debts", "Who owes whom"),
    ("report", "Report for a period"),
    ("last", "Recent records"),
    ("export", "CSV export"),
    ("currency", "Default input currency"),
    ("settings", "Settings"),
    ("lang", "Language"),
    ("set_topic", "Keep records in this topic"),
    ("help", "How to use"),
)

# --- groups with topics (SPEC 14.2) ---
TOPIC_ASK = (
    "This group has topics — choose the one where I keep records. "
    "I won't read messages from the other topics.\n\n"
    "• tap the button below — records will go to the topic of this message;\n"
    "• or send /set_topic in the topic you want;\n"
    "• or send a link to that topic (topic menu → «Copy link»)."
)
BTN_TOPIC_HERE = "📌 Keep records in this topic"
TOPIC_BOUND = (
    "✅ Keeping records in this topic. I don't read the other topics.\n"
    "To move — /set_topic in the topic you want, or send its link here."
)
TOPIC_NOT_FOUND = (
    "I can't write to that topic: it isn't in this group or it's closed. "
    "Check the link or send /set_topic in the topic you want."
)
TOPIC_LINK_OTHER_CHAT = "That link is to a topic of another group — send a link to a topic here."
TOPIC_NO_FORUM = "This group has no topics — I read all messages."
TOPIC_GROUP_ONLY = "/set_topic works in a group with topics."

# --- records ---
NOT_YOUR_BUDGET = "This isn't your budget"
UNCLEAR = "Didn't get that — try something like «taxi 12»."
TOO_LONG = "That message is too long — send the expense briefly, e.g. «taxi 12»."
WAIT = "⏳ Parsing is delayed, I'll record it a bit later"
PROGRESS = "⏳ Recording…"
PROGRESS_VOICE = "🎤 Listening…"
PARSE_FAILED = "Couldn't make sense of it, please send it again"
CORRECTION_FAILED = "Couldn't make sense of the fix — please try again."
TYPE_CHANGE = "A record's type can't be changed. Delete it with «🗑 Delete» and send a new one."
QUESTION_UNCLEAR = "Didn't get the question. Try: «how much did I spend on taxis in September?»"
ALREADY_DELETED = "Already deleted"
BTN_EDIT = "✏ Fix"
BTN_DELETE = "🗑 Delete"
BTN_CANCEL = "↩ Cancel"
VOICE_PLACEHOLDER = "🎤 voice message"
VOICE_TOO_LONG = "That voice message is over a minute — please record a shorter one."
RATE_LIMITED = "Too many messages in a row — give me a minute. I'm skipping these for now."

# post-processing replies (SPEC 7.4)
NO_AMOUNT = "Couldn't find an amount — try something like «taxi 12»"
TOO_BIG = "The amount is over 10,000,000 — please double-check and send it again."
WHICH_CATEGORY = "Which category should I top up?"
HOW_MUCH = "How much?"
BTN_ANSWER_EXPENSE = "💸 Expense"
BTN_ANSWER_INCOME = "💰 Income"
BTN_ANSWER_SAVING = "🏦 Savings"
BTN_ANSWER_DEBT = "🤝 Debt"
TOO_OLD = "I can only record expenses from the last year"
MULTIPLE = "Please send one expense per message"


def unknown_currency(code: str) -> str:
    return f"I don't know the currency {code}"


def future_date(value: date) -> str:
    return f"{date_full(value)} hasn't happened yet — when was it?"


def split_problem(note: str | None, amount: object, reason: str) -> str:
    what = " ".join(str(x) for x in (note, amount) if x) or "record"
    return f"• {what}: {reason}"


def split_not_saved(lines: list[str]) -> str:
    return "Not recorded:\n" + "\n".join(lines)


# --- cards (SPEC 8.4–8.7) ---
INCOME = "💰 Income"
BALANCE = "Balance"


# --- balance reconciliation (specs/v2 В19) ---
BALANCE_PROMPT = "How much money do you have right now — on all accounts and in cash?"
BALANCE_PLACEHOLDER = "1,520"
BALANCE_BAD_AMOUNT = "I didn't get the amount. Send a number, e.g. 1520."
BALANCE_MATCHES = "The balance matches ✅"
BALANCE_NOTE = "balance check"
RECONCILE_CANCELLED = "Reconciliation cancelled — nothing recorded."
BTN_ADJUST_ONLY = "⚖ Just fix the balance"
BTN_RECONCILE = "⚖ Reconcile balance"
ADJUSTMENT_NO_EDIT = "A balance fix can't be edited — delete it and reconcile again."


def reconcile_question(current: str, target: str, diff: str, more: bool) -> str:
    if more:
        return (
            f"The bot has {current}, you have {target} — {diff} more.\n\n"
            "If it's income you didn't record, record it as income.\n"
            "If you just want the balance to match, fix it: it won't show up in income."
        )
    return (
        f"The bot has {current}, you have {target} — {diff} less.\n\n"
        "If it's spending you didn't record, record it as an expense.\n"
        "If you just want the balance to match, fix it: it won't show up in expenses."
    )


def as_income(diff: str) -> str:
    return f"💰 Record income {diff}"


def as_expense(diff: str) -> str:
    return f"💸 Record expense {diff}"


def adjusted(change: str) -> str:
    return f"⚖ Balance fixed: {change}"


def edited_by(name: str) -> str:
    return f"✏ edited by {name}"


def deleted_card(name: str) -> str:
    return f"🗑 Deleted — {name}"


def allocation_head(original: str, category: str, month: int, author: str) -> str:
    return f"➕ {original} → {category} for {MONTHS_NOMINATIVE[month - 1]} — {author}"


def allocation_budget(budget: str, balance: str) -> str:
    return f"   Category budget: {budget} · Balance: {balance}"


def budget_over_balance(value: str) -> str:
    return f"⚠ The budget exceeds the balance by {value}"


def allocation_deleted(name: str) -> str:
    return f"🗑 Top-up cancelled — {name}"


def pace_alert(category: str, forecast: str, budget: str) -> str:
    return f"📈 {category}: at this pace you'll reach ~{forecast} of {budget} by month end."


def limit_alert(category: str, spent: str, budget: str, pct: int, over: bool) -> str:
    head = f"{category}: spent {spent} of {budget} ({pct}%)."
    return f"🔴 Over the limit: {head}" if over else f"⚠ {head}"


def alert_hint(suggestion: str, category: str, balance: str) -> str:
    return f"You can raise the budget: «+{suggestion} {category}». Balance: {balance}."


# --- /budget, month summary, template ---
def budget_head(month: int, period: str, total: str, balance: str) -> str:
    return f"{MONTHS_GENITIVE[month - 1]} budget ({period}): {total} · Balance: {balance}"


def coverage_ok(planned: str) -> str:
    return f"Left in the plan: {planned} — the balance covers it ✅"


def coverage_short(value: str) -> str:
    return f"⚠ The balance falls short of the plan: −{value}"


def budget_not_set(month: int, period: str) -> str:
    return f"No budget set for {MONTHS_GENITIVE[month - 1]} ({period})."


def budget_line(category: str, budget: str, share: int, spent: str, pct: int, mark: str) -> str:
    return f"{category}: {budget} · {share}% · spent {spent} ({pct}%){mark}"


def no_limit(items: str) -> str:
    return f"No limit: {items}"


def spent_of(spent: str, total: str) -> str:
    return f"Total spent: {spent} of {total}"


def spent_total(spent: str) -> str:
    return f"Total spent: {spent}"


def forecast(value: str) -> str:
    return f"Month-end forecast: ~{value}"


def balance(value: str) -> str:
    return f"Balance: {value}"


SET_BUDGET_HINT = "Set a budget per category — /settings → Budget."


def summary_head(month: int, spent: str, total: str) -> str:
    return f"📊 {MONTHS_GENITIVE[month - 1]} wrap-up: spent {spent} of {total}."


def summary_head_no_budget(month: int, spent: str) -> str:
    return f"📊 {MONTHS_GENITIVE[month - 1]} wrap-up: spent {spent}."


def summary_leftover(leftover: str) -> str:
    return f"{leftover} left over."


def summary_overspend(overspend: str) -> str:
    return f"Overspent by {overspend}."


def next_budget(month: int, total: str) -> str:
    return f"{MONTHS_GENITIVE[month - 1]} budget: {total} (from the template)."


def next_budget_not_set(month: int) -> str:
    return f"No budget set for {MONTHS_GENITIVE[month - 1]} — /settings → Budget."


TEMPLATE_EMPTY = "The budget template is empty so far."
TEMPLATE_HEAD = "Budget template (already applies this month):"


def total(value: str) -> str:
    return f"Total: {value}"


# --- questions and reports (SPEC 8.8, 8.9) ---
NOTHING_FOUND = "Found nothing for this period"
INCOMES = "💰 Income"
EXPENSES = "Expenses"
INCOME_ROW = "💰 income"
REPORT_TITLE = "📊 Report"
WEEK_TITLE = "🗓 Week"


def for_month(month: int, year_suffix: str) -> str:
    return f"for {MONTHS_NOMINATIVE[month - 1]}{year_suffix}"


def for_day(label: str) -> str:
    return f"for {label}"


def between(first: str, last: str) -> str:
    return f"from {first} to {last}"


def and_more(n: int) -> str:
    return f"…and {n} more"


def incomes_line(value: str) -> str:
    return f"Income: {value}"


def expenses_line(value: str) -> str:
    return f"Expenses: {value}"


def by_members(items: str) -> str:
    return f"By member: {items}"


def net_line(value: str) -> str:
    return f"Net: {value}"


VS_MONTH = "Vs last month"
VS_WEEK = "Vs last week"
NO_CHANGE = "no change"


def vs_days(days: int) -> str:
    return f"Vs previous {days} days"


def expenses_change(change: str, before: str, now: str) -> str:
    return f"expenses {change} ({before} → {now})"


def incomes_change(change: str) -> str:
    return f"income {change}"


# CSV (SPEC 8.9): English Excel — comma and decimal point
CSV_DELIMITER = ","
TYPE_LABELS = {"EXPENSE": "expense", "INCOME": "income"}

# --- /currency ---
CURRENCY_USAGE = (
    "Example: /currency GEL — amounts without a currency will be recorded in GEL. "
    "Turn off — /currency off."
)
NEED_START = "Set up your personal budget first — /start"


def input_currency_set(code: str) -> str:
    return (
        f"Input currency: {code}. Amounts without a currency will be recorded in {code} "
        "and converted to the base one. Turn off — /currency off"
    )


def input_currency_off(base: str) -> str:
    return f"Input currency is off — amounts without a currency go in {base}."


def input_currency_status(code: str | None, base: str) -> str:
    if code:
        return f"Input currency: {code} (base — {base}). Turn off — /currency off"
    return f"No input currency set — amounts without a currency go in {base}.\n{CURRENCY_USAGE}"


# --- /settings ---
PERSONAL_BUDGET = "personal budget"
BTN_CURRENCY = "💱 Currency"
BTN_CLOSE = "Close"
BTN_RECALC = "✅ Convert"
CHOOSE_BASE_CURRENCY = "Choose the base currency:"
SETTINGS_CLOSED = "Settings closed."
RATES_NOT_READY = "Exchange rates aren't loaded yet — try again in a couple of minutes."


def settings_menu(
    name: str,
    base: str,
    tz: str,
    month_start_day: int,
    alerts: list[int],
    weekly: bool,
    reminder: str | None = None,
) -> str:
    thresholds = ", ".join(f"{t}%" for t in alerts) or "off"
    return (
        f"Settings — {name}\n"
        f"Currency: {base}\n"
        f"Time zone: {tz}\n"
        f"Month starts on day: {month_start_day}\n"
        f"Alerts: {thresholds}\n"
        f"Weekly report: {'on' if weekly else 'off'}\n"
        f"Reminder: {reminder or 'off'}\n"
        f"Language: English"
    )


def base_currency_same(code: str) -> str:
    return f"The base currency is already {code}."


def confirm_recalc(old: str, new: str, count: int) -> str:
    return (
        f"Change the base currency {old} → {new}?\n"
        f"Convert {count} records at the rate of each record's date?"
    )


def base_currency_changed(code: str, count: int) -> str:
    suffix = f" Records converted: {count}." if count else ""
    return f"✅ Base currency: {code}.{suffix}"


def no_rate(code: str) -> str:
    return f"No exchange rate for {code} — the base currency stays the same."


# budget
BTN_BUDGET = "📋 Budget"
TEMPLATE_PROMPT = (
    "Reply to this message with the new template — one category per line:\n"
    "Groceries 400\n"
    "Transport 100\n"
    "Amounts can be added up: «Groceries 100+50+200».\n"
    "It replaces the current one and applies to this month right away. "
    "To clear the template — «clear»."
)
TEMPLATE_PLACEHOLDER = "Groceries 400"
BUDGET_SUGGEST_HEAD = "📊 A budget based on your spending — monthly average:"
BUDGET_SUGGEST_ASK = "Save it as your budget? It takes effect this month right away."
BTN_SAVE_BUDGET = "✅ Save"
BTN_EDIT_BUDGET = "✏ Edit"
BUDGET_SUGGEST_GONE = "This suggestion is out of date."
BUDGET_SUGGEST_LATER = "OK, I won't suggest it for a month. You can set a budget in /settings."
TEMPLATE_EDIT_PROMPT = (
    "Edit the template and send it as a reply to this message — one category per line:"
)
TEMPLATE_CLEARED = "Budget template cleared — there are no category budgets now."
TEMPLATE_NOTHING = "Found no category with an amount. Format: «Groceries 400», one per line."


def category_left(category: str, left: str, budget: str) -> str:
    return f"{category}: {left} left of {budget}"


def category_over(category: str, over: str, budget: str) -> str:
    return f"{category}: over by {over} (budget {budget})"


def template_errors(lines: list[str]) -> str:
    return "Couldn't read these lines (no such category or amount):\n" + "\n".join(
        f"• {x}" for x in lines
    )


# other items
BTN_TIMEZONE = "🕒 Time zone"
BTN_MONTH_DAY = "📅 Month start day"
BTN_CATEGORIES = "🗂 Categories"
BTN_ALERTS = "🔔 Alerts"
BTN_WEEKLY = "🗓 Weekly report"
BTN_ADD = "➕ Expense category"
BTN_ADD_INCOME = "➕ Income category"
BTN_ADD_FUND = "➕ Savings fund"
BTN_RENAME = "✏ Rename"
BTN_ARCHIVE = "🗄 Archive"
BTN_BACK = "↩ Back"
CHOOSE_MONTH_DAY = "Which day does the budget month start on? The change applies right away."
CHOOSE_CATEGORY = "Choose a category:"
ASK_CATEGORY_NAME = "Send the new category's name, emoji welcome: «🐱 Cat»"
ASK_CATEGORY_RENAME = "Send the new name, emoji welcome: «🐱 Cat»"
CATEGORY_PLACEHOLDER = "🐱 Cat"
ASK_ALERTS = "Send thresholds in percent, comma-separated, e.g. «80, 100». No alerts — «none»."


def timezone_set(tz: str, period: str) -> str:
    return f"Time zone: {tz}. Current budget month: {period}."


def month_day_set(day: int, period: str) -> str:
    return f"Month starts on day {day}. Current budget month: {period}, then from day {day}."


def categories_list(
    expense: list[str], income: list[str], archived: int, savings: list[str] | None = None
) -> str:
    text = "Expense categories:\n" + "\n".join(expense)
    text += "\n\nIncome categories:\n" + "\n".join(income)
    if savings:
        text += "\n\nSavings funds:\n" + "\n".join(savings)
    if archived:
        text += f"\n\nArchived: {archived}"
    return text


def category_added(label: str) -> str:
    return f"Added the category {label}"


def category_renamed(label: str) -> str:
    return f"The category is now called {label}"


BTN_FROM_CATALOG = "📚 From the catalog"
CHOOSE_FROM_CATALOG = "Which category should I turn on?"
CATALOG_EMPTY = "No more categories in the catalog."
BTN_ENABLE_CATEGORY = "✅ Turn on"
BTN_NO_THANKS = "No, thanks"


def suggest_category(label: str) -> str:
    """Card line: the model picked a hidden catalog category (specs/v2 В9)."""
    return f"💡 Looks like {label} — turn this category on?"


def category_enabled(label: str) -> str:
    return f"{label} is on."


def category_archived(label: str) -> str:
    return f"{label} is archived. Old records stay in it."


def alerts_set(values: list[int]) -> str:
    if not values:
        return "Alerts are off."
    return "Alerts: " + ", ".join(f"{v}%" for v in values)


BTN_REMINDER = "🔔 Reminder"
BTN_OFF = "Off"
CHOOSE_REMINDER = "When should I remind you if nothing was recorded that day?"
REMINDER_TEXT = "Nothing recorded today — any spending?"


def reminder_set(at: str | None) -> str:
    return (
        f"Reminder: every evening at {at} if there are no records that day."
        if at
        else ("Reminder is off.")
    )


def weekly_set(enabled: bool) -> str:
    return "Weekly report is on." if enabled else "Weekly report is off."


def settings_error(code: str, value: object = None) -> str:
    """/settings input error: services.spaces.SettingsInputError(code, value)."""
    match code:
        case "timezone":
            return "I don't know that time zone"
        case "month_day":
            return "The month start day is 1 to 28"
        case "category_name":
            return f"A category name is 1 to {value} characters"
        case "category_exists":
            return f"The category «{value}» already exists"
        case "category_missing":
            return "Category not found"
        case "category_default":
            return f"«{value}» can't be archived"
        case "thresholds_format":
            return "Thresholds are whole percents, comma-separated, e.g. «80, 100»"
        case _:
            return "Thresholds are 1 to 200 %, e.g. «80, 100»"


# --- reports in private chat ---
NO_RECORDS = "No records yet."
NO_FAMILIES = "You're not in any family budget yet. Add the bot to your family's group chat."
CHOOSE_FAMILY = "Which family budget should I show?"
PRIVATE_ONLY = "This command works only in a private chat with the bot."
PERIOD_HELP = (
    "Didn't get the period. Examples: /report, /report week, /report last month, "
    "/report september, /report 2026-09"
)


# --- savings (specs/v2 В5) ---
NO_FUNDS = "No savings funds — add one in /settings → Categories."


def saving_out(original: str, fund: str) -> str:
    return f"🏦 {original} → {fund}"


def saving_in(original: str, fund: str) -> str:
    return f"🏦 {original} ← {fund}"


def saving_interest(value: str, category: str) -> str:
    return f"+ {value} above the fund — income {category}"


def fund_line(fund: str, balance: str) -> str:
    return f"In the fund: {fund} · Balance: {balance}"


def funds(items: str) -> str:
    return f"Savings: {items}"


NO_SAVINGS = "No savings yet. To put money aside, write: “put 5000 into emergency fund”."


def savings_total(value: str) -> str:
    return f"🏦 Savings: {value}"


def balance_answer(value: str) -> str:
    return f"💰 Balance: {value}"


def transfer(original: str, source: str, target: str) -> str:
    return f"🔁 {original}: {source} → {target}"


def fund_short(fund: str, available: str) -> str:
    return f"The {fund} fund has only {available} — can't move more."


# --- debts (specs/v2 В6) ---
DEBT_WHO = "Who is the debt with?"
DEBT_DIRECTION = "Did you lend or borrow?"
NO_DEBTS = "No debts"
EDIT_BY_REPLY = "Reply to the card with a fix, e.g. «not 50, but 30»."


def debt_lent(original: str) -> str:
    return f"🤝 Lent {original}"


def debt_repaid_to_me(original: str) -> str:
    return f"🤝 Paid back to you {original}"


def debt_borrowed(original: str) -> str:
    return f"🤝 Borrowed {original}"


def debt_repaid_by_me(original: str) -> str:
    return f"🤝 Paid back {original}"


def owes_you(name: str, value: str) -> str:
    return f"{name}: owes you {value}"


def you_owe(name: str, value: str) -> str:
    return f"{name}: you owe {value}"


def settled(name: str) -> str:
    return f"{name}: settled ✅"


def owed_to_you(items: str) -> str:
    return f"Owed to you: {items}"


def you_owe_list(items: str) -> str:
    return f"You owe: {items}"


# --- card edit menu (specs/v2 В7) ---
BTN_EDIT_TYPE = "Type"
BTN_EDIT_CATEGORY = "Category"
BTN_EDIT_AMOUNT = "Amount"
BTN_EDIT_CURRENCY = "Currency"
BTN_DONE = "↩ Done"
BTN_BACK_EDIT = "↩ Back"
BTN_NEW_CATEGORY = "➕ New category"
BTN_TO_BUDGET = "➕ To category budget"
BTN_OTHER_CURRENCY = "Other"
ASK_NEW_AMOUNT = "New amount?"
ASK_NEW_CURRENCY = "Three-letter currency code, e.g. USD"
BAD_AMOUNT = "I didn't get the amount. Send a number, e.g. 1100 or 100+50."
DEBT_NAME_PLACEHOLDER = "Sam"
CANNOT_TO_BUDGET = "This record can't become a budget top-up."
