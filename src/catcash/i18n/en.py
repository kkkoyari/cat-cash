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
}

# --- help and onboarding ---
RECORD_EXAMPLES = (
    "Just send me a message:\n"
    "• taxi 12\n"
    "• groceries 34 yesterday\n"
    "• 50 lari khinkali\n"
    "• +5000 salary — income\n"
    "• +200 groceries — top up a category from the extra balance\n"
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

ASK_CURRENCY = (
    "Hi! I'm CatCash 🐱 — I'll help you keep track of money.\n\n"
    "Choose the currency of your personal budget:"
)
CURRENCY_OTHER = "Other"
ASK_CURRENCY_CODE = "Send me a three-letter currency code, e.g. KZT."
BAD_CURRENCY_CODE = "That doesn't look like a currency code. I need three Latin letters, e.g. KZT."
CURRENCY_LOCKED = "The currency can't be changed here anymore — use /settings."


def currency_chosen(code: str) -> str:
    return f"Personal budget currency: {code}"


def ask_timezone(tz: str, offset: str) -> str:
    return f"Is your time zone {tz} ({offset})?"


TZ_YES = "✅ Yes"
TZ_LIST = "Choose from a list"
CHOOSE_TIMEZONE = "Choose your time zone:"
SEND_LOCATION_HINT = "Or send your location — I'll figure out the time zone from it."
SEND_LOCATION = "📍 Send location"
LOCATION_UNKNOWN = "Couldn't get a time zone from that location. Please pick one from the list."


def timezone_chosen(tz: str, offset: str) -> str:
    return f"Time zone: {tz} ({offset})"


ONBOARDING_DONE = (
    f"All set! {RECORD_EXAMPLES}\n\n"
    "You can set a budget per category in /settings — that's optional. "
    "Quick buttons are below the input field."
)

GROUP_WELCOME = (
    "Hi! I'm CatCash 🐱 — I'll keep this chat's shared budget.\n\n"
    f"{RECORD_EXAMPLES}\n\n"
    "Currency, time zone and category budgets are in /settings, language — /lang."
)

# --- language (SPEC 16) ---
SWITCH_LANGUAGE = "🇷🇺 Переключить на русский"  # button to the other language, in that language
CHOOSE_LANGUAGE = "Choose a language:"
LANGUAGE_SET = "Done — I speak English now 🐱"
LANGUAGE_CATEGORIES_RENAMED = "I renamed the starter categories too."
BTN_LANGUAGE = "🌐 Language"

# --- bottom menu (SPEC 16) ---
MENU_BUDGET = "📊 Budget"
MENU_REPORT = "📈 Report"
MENU_LAST = "🧾 Recent"
MENU_CATEGORIES = "🗂 Categories"
MENU_FAMILIES = "👨‍👩‍👧 Families"
MENU_SETTINGS = "⚙️ Settings"
MENU_LANGUAGE = "🌐 Русский"
MENU_PLACEHOLDER = "taxi 12"
MENU_HINT = "🐱 Quick buttons are below the input field 👇"

# Telegram command menu (set_my_commands)
COMMANDS_PRIVATE = (
    ("budget", "This month's budget"),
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
WAIT = "⏳ I'll record it a bit later"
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
EXTRA_BALANCE = "Extra balance"
EXTRA_NEGATIVE = "⚠ The extra balance went negative"


def edited_by(name: str) -> str:
    return f"✏ edited by {name}"


def deleted_card(name: str) -> str:
    return f"🗑 Deleted — {name}"


def allocation_head(original: str, category: str, month: int, author: str) -> str:
    return f"➕ {original} → {category} for {MONTHS_NOMINATIVE[month - 1]} — {author}"


def allocation_budget(budget: str, extra: str) -> str:
    return f"   Category budget: {budget} · Extra balance: {extra}"


def allocation_deleted(name: str) -> str:
    return f"🗑 Top-up cancelled — {name}"


def pace_alert(category: str, forecast: str, budget: str) -> str:
    return f"📈 {category}: at this pace you'll reach ~{forecast} of {budget} by month end."


def limit_alert(category: str, spent: str, budget: str, pct: int, over: bool) -> str:
    head = f"{category}: spent {spent} of {budget} ({pct}%)."
    return f"🔴 Over the limit: {head}" if over else f"⚠ {head}"


def alert_hint(suggestion: str, category: str, extra: str) -> str:
    return (
        f"You can top it up from the extra balance: «+{suggestion} {category}». "
        f"Extra balance: {extra}."
    )


# --- /budget, month summary, template ---
def budget_head(month: int, period: str, total: str) -> str:
    return f"{MONTHS_GENITIVE[month - 1]} budget ({period}): {total}"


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


def extra_balance(value: str) -> str:
    return f"Extra balance: {value}"


SET_BUDGET_HINT = "Set a budget per category — /settings → Budget."


def summary_head(month: int, spent: str, total: str) -> str:
    return f"📊 {MONTHS_GENITIVE[month - 1]} wrap-up: spent {spent} of {total}."


def summary_head_no_budget(month: int, spent: str) -> str:
    return f"📊 {MONTHS_GENITIVE[month - 1]} wrap-up: spent {spent}."


def summary_leftover(leftover: str, extra: str) -> str:
    return f"The {leftover} left over went to the extra balance → {extra}."


def summary_overspend(overspend: str, extra: str) -> str:
    return f"The {overspend} overspend came out of the extra balance → {extra}."


def next_budget(month: int, total: str) -> str:
    return f"{MONTHS_GENITIVE[month - 1]} budget: {total} (from the template)."


def next_budget_not_set(month: int) -> str:
    return f"No budget set for {MONTHS_GENITIVE[month - 1]} — /settings → Budget."


TEMPLATE_EMPTY = "The budget template is empty so far."
TEMPLATE_HEAD = "Budget template (applies from next month):"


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
    name: str, base: str, tz: str, month_start_day: int, alerts: list[int], weekly: bool
) -> str:
    thresholds = ", ".join(f"{t}%" for t in alerts) or "off"
    return (
        f"Settings — {name}\n"
        f"Currency: {base}\n"
        f"Time zone: {tz}\n"
        f"Month starts on day: {month_start_day}\n"
        f"Alerts: {thresholds}\n"
        f"Weekly report: {'on' if weekly else 'off'}\n"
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
    "It replaces the current one and applies from next month. "
    "To clear the template — «clear»."
)
TEMPLATE_PLACEHOLDER = "Groceries 400"
TEMPLATE_CLEARED = "Budget template cleared — from next month there will be no category budgets."
TEMPLATE_NOTHING = "Found no category with an amount. Format: «Groceries 400», one per line."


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
BTN_RENAME = "✏ Rename"
BTN_ARCHIVE = "🗄 Archive"
BTN_BACK = "↩ Back"
CHOOSE_MONTH_DAY = "Which day does the budget month start on? Applies from next month."
CHOOSE_CATEGORY = "Choose a category:"
ASK_CATEGORY_NAME = "Send the new category's name, emoji welcome: «🐱 Cat»"
ASK_CATEGORY_RENAME = "Send the new name, emoji welcome: «🐱 Cat»"
CATEGORY_PLACEHOLDER = "🐱 Cat"
ASK_ALERTS = "Send thresholds in percent, comma-separated, e.g. «80, 100». No alerts — «none»."
FROM_NEXT_PERIOD = "Applies from next month."


def timezone_set(tz: str) -> str:
    return f"Time zone: {tz}. {FROM_NEXT_PERIOD}"


def month_day_set(day: int) -> str:
    return f"Month starts on day {day}. {FROM_NEXT_PERIOD}"


def categories_list(expense: list[str], income: list[str], archived: int) -> str:
    text = "Expense categories:\n" + "\n".join(expense)
    text += "\n\nIncome categories:\n" + "\n".join(income)
    if archived:
        text += f"\n\nArchived: {archived}"
    return text


def category_added(label: str) -> str:
    return f"Added the category {label}"


def category_renamed(label: str) -> str:
    return f"The category is now called {label}"


def category_archived(label: str) -> str:
    return f"{label} is archived. Old records stay in it."


def alerts_set(values: list[int]) -> str:
    if not values:
        return "Alerts are off."
    return "Alerts: " + ", ".join(f"{v}%" for v in values)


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
