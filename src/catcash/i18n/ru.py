"""Русские тексты бота. Набор имён — тот же, что в en.py (проверяет tests/unit/test_i18n.py)."""

from datetime import date

CODE = "ru"
NAME = "🇷🇺 Русский"

# --- числа и даты ---
THOUSANDS_SEP = "\u00a0"  # неразрывный пробел: 1 200
DECIMAL_SEP = ","
MONTHS_SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
MONTHS_GENITIVE = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)  # fmt: skip
MONTHS_NOMINATIVE = (
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
)  # fmt: skip
TODAY = "сегодня"
YESTERDAY = "вчера"


def date_short(value: date) -> str:
    return f"{value.day} {MONTHS_SHORT[value.month - 1]}"


def date_range(first: date, last: date) -> str:
    """«1–31 окт» или «25 сен – 24 окт»."""
    if first == last:
        return date_short(first)
    if first.month == last.month:
        return f"{first.day}–{last.day} {MONTHS_SHORT[last.month - 1]}"
    return f"{date_short(first)} – {date_short(last)}"


def date_full(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def plural_records(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} запись"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} записи"
    return f"{n} записей"


# --- стартовые справочники (SPEC 6, 16) ---
PERSONAL_SPACE_NAME = "Личный"
FAMILY_SPACE_NAME = "Семья"
CATEGORY_NAMES = {
    "groceries": "Продукты",
    "cafes": "Кафе и рестораны",
    "home": "Дом",
    "transport": "Транспорт",
    "health": "Здоровье",
    "entertainment": "Развлечения",
    "subscriptions": "Подписки",
    "gifts": "Подарки",
    "other": "Другое",
    "salary": "Зарплата",
    "side_jobs": "Подработка",
    "refunds": "Возвраты",
    "interest": "Проценты и кэшбэк",
    "other_income": "Прочие доходы",
}

# --- справка и онбординг ---
RECORD_EXAMPLES = (
    "Как записывать — просто пишите сообщением:\n"
    "• такси 1200\n"
    "• продукты 3400 вчера\n"
    "• 50 лари хинкали\n"
    "• +50000 зарплата — доход\n"
    "• +2000 продукты — добавить в категорию из экстра-баланса\n"
    "• сколько мы потратили на такси в сентябре?"
)

HELP = (
    f"{RECORD_EXAMPLES}\n\n"
    "Каждую запись можно исправить или удалить кнопками под ответом.\n\n"
    "Команды:\n"
    "/budget — бюджет текущего месяца\n"
    "/report — отчёт за период\n"
    "/last — последние записи\n"
    "/family — семейный бюджет (в личке)\n"
    "/export — выгрузка в CSV\n"
    "/currency — валюта ввода по умолчанию\n"
    "/settings — валюта, пояс, бюджет, категории\n"
    "/lang — язык: русский или английский\n"
    "/set_topic — в группе с топиками: вести учёт в этом топике"
)

START_AGAIN = f"Личный бюджет уже настроен.\n\n{HELP}"

ASK_CURRENCY = "Привет! Я CatCash 🐱 — помогу вести учёт денег.\n\nВыберите валюту личного бюджета:"
CURRENCY_OTHER = "Другая"
ASK_CURRENCY_CODE = "Напишите трёхбуквенный код валюты, например KZT."
BAD_CURRENCY_CODE = "Не понял код валюты. Нужны три латинские буквы, например KZT."
CURRENCY_LOCKED = "Валюту уже не сменить здесь — используйте /settings."


def currency_chosen(code: str) -> str:
    return f"Валюта личного бюджета: {code}"


def ask_timezone(tz: str, offset: str) -> str:
    return f"Ваш часовой пояс — {tz} ({offset})?"


TZ_YES = "✅ Да"
TZ_LIST = "Выбрать из списка"
CHOOSE_TIMEZONE = "Выберите часовой пояс:"
SEND_LOCATION_HINT = "Или отправьте геопозицию — определю пояс по ней."
SEND_LOCATION = "📍 Отправить геопозицию"
LOCATION_UNKNOWN = "Не получилось определить пояс по геопозиции. Выберите из списка."


def timezone_chosen(tz: str, offset: str) -> str:
    return f"Часовой пояс: {tz} ({offset})"


ONBOARDING_DONE = (
    f"Готово! {RECORD_EXAMPLES}\n\n"
    "Бюджет по категориям можно задать в /settings — это необязательно. "
    "Быстрые кнопки — под строкой ввода."
)

GROUP_WELCOME = (
    "Привет! Я CatCash 🐱 — буду вести общий бюджет этого чата.\n\n"
    f"{RECORD_EXAMPLES}\n\n"
    "Валюта, часовой пояс и бюджет по категориям — в /settings, язык — /lang."
)

# --- язык (SPEC 16) ---
SWITCH_LANGUAGE = "🇬🇧 Switch to English"  # кнопка на другой язык — подпись на нём
CHOOSE_LANGUAGE = "Выберите язык:"
LANGUAGE_SET = "Готово, говорю по-русски 🐱"
LANGUAGE_CATEGORIES_RENAMED = "Стартовые категории тоже переименовала."
BTN_LANGUAGE = "🌐 Язык"

# --- нижнее меню (SPEC 16) ---
MENU_BUDGET = "📊 Бюджет"
MENU_REPORT = "📈 Отчёт"
MENU_LAST = "🧾 Последние"
MENU_CATEGORIES = "🗂 Категории"
MENU_FAMILIES = "👨‍👩‍👧 Семьи"
MENU_SETTINGS = "⚙️ Настройки"
MENU_LANGUAGE = "🌐 English"
MENU_PLACEHOLDER = "такси 1200"
MENU_HINT = "🐱 Быстрые кнопки — под строкой ввода 👇"

# меню команд Telegram (set_my_commands)
COMMANDS_PRIVATE = (
    ("budget", "Бюджет текущего месяца"),
    ("report", "Отчёт за период"),
    ("last", "Последние записи"),
    ("family", "Семейный бюджет"),
    ("export", "Выгрузка в CSV"),
    ("currency", "Валюта ввода по умолчанию"),
    ("settings", "Настройки"),
    ("lang", "Язык"),
    ("help", "Как пользоваться"),
)
COMMANDS_GROUP = (
    ("budget", "Бюджет текущего месяца"),
    ("report", "Отчёт за период"),
    ("last", "Последние записи"),
    ("export", "Выгрузка в CSV"),
    ("currency", "Валюта ввода по умолчанию"),
    ("settings", "Настройки"),
    ("lang", "Язык"),
    ("set_topic", "Вести учёт в этом топике"),
    ("help", "Как пользоваться"),
)

# --- группы с топиками (SPEC 14.2) ---
TOPIC_ASK = (
    "В этой группе включены топики — выберите, в каком вести учёт. "
    "Сообщения из остальных топиков я читать не буду.\n\n"
    "• нажмите кнопку ниже — учёт будет в топике, где это сообщение;\n"
    "• или напишите /set_topic в нужном топике;\n"
    "• или пришлите ссылку на нужный топик (в меню топика — «Копировать ссылку»)."
)
BTN_TOPIC_HERE = "📌 Вести учёт в этом топике"
TOPIC_BOUND = (
    "✅ Веду учёт в этом топике. Сообщения из других топиков не читаю.\n"
    "Сменить топик — /set_topic в нужном топике или ссылка на него сюда."
)
TOPIC_NOT_FOUND = (
    "Не могу писать в этот топик: его нет в группе или он закрыт. "
    "Проверьте ссылку или напишите /set_topic в нужном топике."
)
TOPIC_LINK_OTHER_CHAT = "Это ссылка на топик другой группы — пришлите ссылку на топик этой."
TOPIC_NO_FORUM = "В этой группе нет топиков — я читаю все сообщения."
TOPIC_GROUP_ONLY = "/set_topic работает в группе с топиками."

# --- записи ---
NOT_YOUR_BUDGET = "Это не ваш бюджет"
UNCLEAR = "Не понял — напишите, например, «такси 1200»."
TOO_LONG = "Слишком длинное сообщение — пришлите трату коротко, например «такси 1200»."
WAIT = "⏳ Запишу чуть позже"
PARSE_FAILED = "Не получилось разобрать, отправьте ещё раз"
CORRECTION_FAILED = "Не получилось разобрать исправление — попробуйте ещё раз."
TYPE_CHANGE = "Тип записи менять нельзя. Удалите эту запись кнопкой «🗑 Удалить» и пришлите новую."
QUESTION_UNCLEAR = "Не понял вопрос. Спросите, например: «сколько я потратил на такси в сентябре?»"
ALREADY_DELETED = "Запись уже удалена"
BTN_EDIT = "✏ Исправить"
BTN_DELETE = "🗑 Удалить"
BTN_CANCEL = "↩ Отмена"
VOICE_PLACEHOLDER = "🎤 голосовое"
VOICE_TOO_LONG = "Голосовое длиннее минуты — запишите, пожалуйста, покороче."
RATE_LIMITED = "Слишком много сообщений подряд — подождите минуту. Пока пропускаю их без записи."

# ответы пост-обработки разбора (SPEC 7.4)
NO_AMOUNT = "Не нашёл сумму — напишите, например, «такси 1200»"
TOO_BIG = "Сумма больше 10 000 000 — проверьте, пожалуйста, и пришлите ещё раз."
WHICH_CATEGORY = "В какую категорию добавить?"
TOO_OLD = "Можно записывать траты не старше года"
MULTIPLE = "Пришлите траты по одной в сообщении"


def unknown_currency(code: str) -> str:
    return f"Не знаю валюту {code}"


def future_date(value: date) -> str:
    return f"Дата {date_full(value)} ещё не наступила — когда была трата?"


def split_problem(note: str | None, amount: object, reason: str) -> str:
    what = " ".join(str(x) for x in (note, amount) if x) or "запись"
    return f"• {what}: {reason}"


def split_not_saved(lines: list[str]) -> str:
    return "Не записала:\n" + "\n".join(lines)


# --- карточки (SPEC 8.4–8.7) ---
INCOME = "💰 Доход"
EXTRA_BALANCE = "Экстра-баланс"
EXTRA_NEGATIVE = "⚠ Экстра-баланс ушёл в минус"


def edited_by(name: str) -> str:
    return f"✏ изменил(а) {name}"


def deleted_card(name: str) -> str:
    return f"🗑 Удалено — {name}"


def allocation_head(original: str, category: str, month: int, author: str) -> str:
    return f"➕ {original} → {category} на {MONTHS_NOMINATIVE[month - 1]} — {author}"


def allocation_budget(budget: str, extra: str) -> str:
    return f"   Бюджет категории: {budget} · Экстра-баланс: {extra}"


def allocation_deleted(name: str) -> str:
    return f"🗑 Добавка отменена — {name}"


def pace_alert(category: str, forecast: str, budget: str) -> str:
    return f"📈 {category}: при текущем темпе к концу месяца выйдет ~{forecast} из {budget}."


def limit_alert(category: str, spent: str, budget: str, pct: int, over: bool) -> str:
    head = f"{category}: потрачено {spent} из {budget} ({pct}%)."
    return f"🔴 Лимит превышен: {head}" if over else f"⚠ {head}"


def alert_hint(suggestion: str, category: str, extra: str) -> str:
    return f"Можно добавить из экстра-баланса: «+{suggestion} {category}». Экстра-баланс: {extra}."


# --- /budget, итог месяца, шаблон ---
def budget_head(month: int, period: str, total: str) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]} ({period}): {total}"


def budget_not_set(month: int, period: str) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]} ({period}) не задан."


def budget_line(category: str, budget: str, share: int, spent: str, pct: int, mark: str) -> str:
    return f"{category}: {budget} · {share}% · потрачено {spent} ({pct}%){mark}"


def no_limit(items: str) -> str:
    return f"Без лимита: {items}"


def spent_of(spent: str, total: str) -> str:
    return f"Итого потрачено: {spent} из {total}"


def spent_total(spent: str) -> str:
    return f"Итого потрачено: {spent}"


def forecast(value: str) -> str:
    return f"Прогноз на конец месяца: ~{value}"


def extra_balance(value: str) -> str:
    return f"Экстра-баланс: {value}"


SET_BUDGET_HINT = "Задать бюджет по категориям — /settings → Бюджет."


def summary_head(month: int, spent: str, total: str) -> str:
    return f"📊 Итог {MONTHS_GENITIVE[month - 1]}: потрачено {spent} из {total}."


def summary_head_no_budget(month: int, spent: str) -> str:
    return f"📊 Итог {MONTHS_GENITIVE[month - 1]}: потрачено {spent}."


def summary_leftover(leftover: str, extra: str) -> str:
    return f"Остаток {leftover} ушёл в экстра-баланс → {extra}."


def summary_overspend(overspend: str, extra: str) -> str:
    return f"Перерасход {overspend} списан с экстра-баланса → {extra}."


def next_budget(month: int, total: str) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]}: {total} (по шаблону)."


def next_budget_not_set(month: int) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]} не задан — /settings → Бюджет."


TEMPLATE_EMPTY = "Шаблон бюджета пока пуст."
TEMPLATE_HEAD = "Шаблон бюджета (действует со следующего месяца):"


def total(value: str) -> str:
    return f"Итого: {value}"


# --- вопросы и отчёты (SPEC 8.8, 8.9) ---
NOTHING_FOUND = "За этот период ничего не нашёл"
INCOMES = "💰 Доходы"
EXPENSES = "Расходы"
INCOME_ROW = "💰 доход"
REPORT_TITLE = "📊 Отчёт"
WEEK_TITLE = "🗓 Неделя"


def for_month(month: int, year_suffix: str) -> str:
    return f"за {MONTHS_NOMINATIVE[month - 1]}{year_suffix}"


def for_day(label: str) -> str:
    return f"за {label}"


def between(first: str, last: str) -> str:
    return f"с {first} по {last}"


def and_more(n: int) -> str:
    return f"…и ещё {n}"


def incomes_line(value: str) -> str:
    return f"Доходы: {value}"


def expenses_line(value: str) -> str:
    return f"Расходы: {value}"


def by_members(items: str) -> str:
    return f"По участникам: {items}"


def net_line(value: str) -> str:
    return f"Итог: {value}"


VS_MONTH = "К прошлому месяцу"
VS_WEEK = "К прошлой неделе"
NO_CHANGE = "без изменений"


def vs_days(days: int) -> str:
    return f"К предыдущим {days} дн."


def expenses_change(change: str, before: str, now: str) -> str:
    return f"расходы {change} ({before} → {now})"


def incomes_change(change: str) -> str:
    return f"доходы {change}"


# CSV (SPEC 8.9): для Excel с русской локалью — «;» и десятичная запятая
CSV_DELIMITER = ";"
TYPE_LABELS = {"EXPENSE": "расход", "INCOME": "доход"}

# --- /currency ---
CURRENCY_USAGE = (
    "Пример: /currency GEL — суммы без валюты буду записывать в GEL. Выключить — /currency off."
)
NEED_START = "Сначала настройте личный бюджет — /start"


def input_currency_set(code: str) -> str:
    return (
        f"Валюта ввода: {code}. Суммы без валюты буду записывать в {code} "
        "и пересчитывать в базовую. Выключить — /currency off"
    )


def input_currency_off(base: str) -> str:
    return f"Валюта ввода выключена — суммы без валюты записываю в {base}."


def input_currency_status(code: str | None, base: str) -> str:
    if code:
        return f"Валюта ввода: {code} (базовая — {base}). Выключить — /currency off"
    return f"Валюта ввода не задана — суммы без валюты записываю в {base}.\n{CURRENCY_USAGE}"


# --- /settings ---
PERSONAL_BUDGET = "личный бюджет"
BTN_CURRENCY = "💱 Валюта"
BTN_CLOSE = "Закрыть"
BTN_RECALC = "✅ Пересчитать"
CHOOSE_BASE_CURRENCY = "Выберите базовую валюту:"
SETTINGS_CLOSED = "Настройки закрыты."
RATES_NOT_READY = "Курсы валют ещё не загружены — попробуйте через пару минут."


def settings_menu(
    name: str, base: str, tz: str, month_start_day: int, alerts: list[int], weekly: bool
) -> str:
    thresholds = ", ".join(f"{t}%" for t in alerts) or "выключены"
    return (
        f"Настройки — {name}\n"
        f"Валюта: {base}\n"
        f"Часовой пояс: {tz}\n"
        f"День начала месяца: {month_start_day}\n"
        f"Алерты: {thresholds}\n"
        f"Еженедельный отчёт: {'вкл' if weekly else 'выкл'}\n"
        f"Язык: русский"
    )


def base_currency_same(code: str) -> str:
    return f"Базовая валюта уже {code}."


def confirm_recalc(old: str, new: str, count: int) -> str:
    return (
        f"Сменить базовую валюту {old} → {new}?\n"
        f"Пересчитать {count} записей по курсу на дату каждой записи?"
    )


def base_currency_changed(code: str, count: int) -> str:
    suffix = f" Пересчитано записей: {count}." if count else ""
    return f"✅ Базовая валюта: {code}.{suffix}"


def no_rate(code: str) -> str:
    return f"Нет курса для {code} — базовую валюту не поменяла."


# бюджет
BTN_BUDGET = "📋 Бюджет"
TEMPLATE_PROMPT = (
    "Пришлите новый шаблон ответом на это сообщение — по строке на категорию:\n"
    "Продукты 40000\n"
    "Транспорт 10000\n"
    "Суммы можно складывать: «Продукты 100+50+200».\n"
    "Шаблон заменит текущий и начнёт действовать со следующего месяца. "
    "Очистить шаблон — «очистить»."
)
TEMPLATE_PLACEHOLDER = "Продукты 40000"
TEMPLATE_CLEARED = "Шаблон бюджета очищен — со следующего месяца бюджета по категориям не будет."
TEMPLATE_NOTHING = (
    "Не нашёл ни одной категории с суммой. Формат: «Продукты 40000», по строке на категорию."
)


def template_errors(lines: list[str]) -> str:
    return "Не понял строки (нет такой категории или суммы):\n" + "\n".join(f"• {x}" for x in lines)


# остальные пункты
BTN_TIMEZONE = "🕒 Часовой пояс"
BTN_MONTH_DAY = "📅 День начала месяца"
BTN_CATEGORIES = "🗂 Категории"
BTN_ALERTS = "🔔 Алерты"
BTN_WEEKLY = "🗓 Еженедельный отчёт"
BTN_ADD = "➕ Категория расходов"
BTN_ADD_INCOME = "➕ Категория доходов"
BTN_RENAME = "✏ Переименовать"
BTN_ARCHIVE = "🗄 В архив"
BTN_BACK = "↩ Назад"
CHOOSE_MONTH_DAY = "С какого числа начинается бюджетный месяц? Изменение — со следующего месяца."
CHOOSE_CATEGORY = "Выберите категорию:"
ASK_CATEGORY_NAME = "Напишите название новой категории, можно с эмодзи: «🐱 Кот»"
ASK_CATEGORY_RENAME = "Напишите новое название, можно с эмодзи: «🐱 Кот»"
CATEGORY_PLACEHOLDER = "🐱 Кот"
ASK_ALERTS = "Пришлите пороги в процентах через запятую, например «80, 100». Без алертов — «нет»."
FROM_NEXT_PERIOD = "Действует со следующего месяца."


def timezone_set(tz: str) -> str:
    return f"Часовой пояс: {tz}. {FROM_NEXT_PERIOD}"


def month_day_set(day: int) -> str:
    return f"День начала месяца: {day}. {FROM_NEXT_PERIOD}"


def categories_list(expense: list[str], income: list[str], archived: int) -> str:
    text = "Категории расходов:\n" + "\n".join(expense)
    text += "\n\nКатегории доходов:\n" + "\n".join(income)
    if archived:
        text += f"\n\nВ архиве: {archived}"
    return text


def category_added(label: str) -> str:
    return f"Добавила категорию {label}"


def category_renamed(label: str) -> str:
    return f"Теперь категория называется {label}"


def category_archived(label: str) -> str:
    return f"Категория {label} — в архиве. Старые записи остаются в ней."


def alerts_set(values: list[int]) -> str:
    if not values:
        return "Алерты выключены."
    return "Алерты: " + ", ".join(f"{v}%" for v in values)


def weekly_set(enabled: bool) -> str:
    return "Еженедельный отчёт включён." if enabled else "Еженедельный отчёт выключен."


def settings_error(code: str, value: object = None) -> str:
    """Ошибка ввода в /settings: services.spaces.SettingsInputError(code, value)."""
    match code:
        case "timezone":
            return "Не знаю такого часового пояса"
        case "month_day":
            return "День начала месяца — от 1 до 28"
        case "category_name":
            return f"Название категории — от 1 до {value} символов"
        case "category_exists":
            return f"Категория «{value}» уже есть"
        case "category_missing":
            return "Категория не найдена"
        case "category_default":
            return f"Категорию «{value}» архивировать нельзя"
        case "thresholds_format":
            return "Пороги — целые проценты через запятую, например «80, 100»"
        case _:
            return "Пороги — от 1 до 200 %, например «80, 100»"


# --- отчёты в личке ---
NO_RECORDS = "Записей пока нет."
NO_FAMILIES = (
    "Вы пока не участник ни одного семейного бюджета. Добавьте бота в групповой чат семьи."
)
CHOOSE_FAMILY = "Какой семейный бюджет показать?"
PRIVATE_ONLY = "Эта команда работает только в личке с ботом."
PERIOD_HELP = (
    "Не понял период. Примеры: /report, /report неделя, /report прошлый месяц, "
    "/report сентябрь, /report 2026-09"
)
