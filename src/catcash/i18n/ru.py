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
    "cushion": "Подушка безопасности",
    "savings": "Накопления",
    "investments": "Инвестиции",
    # каталог (specs/v2 В9)
    "pets": "Питомцы",
    "kids": "Дети",
    "education": "Образование",
    "clothes": "Одежда",
    "beauty": "Красота",
    "sport": "Спорт",
    "travel": "Путешествия",
    "telecom": "Связь и интернет",
    "utilities": "Коммунальные",
    "rent": "Аренда",
    "car": "Авто",
    "electronics": "Техника",
    "hobby": "Хобби",
    "charity": "Благотворительность",
    "taxes": "Налоги и сборы",
    "loans": "Кредиты",
    "alcohol": "Алкоголь",
    "tobacco": "Табак",
    "insurance": "Страховка",
    "courses": "Курсы",
}

# --- справка и онбординг ---
RECORD_EXAMPLES = (
    "Как записывать — просто пишите сообщением:\n"
    "• такси 1200\n"
    "• продукты 3400 вчера\n"
    "• 50 лари хинкали\n"
    "• +50000 зарплата — доход\n"
    "• +2000 продукты — увеличить бюджет категории в этом месяце\n"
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


def onboarding_confirm(currency: str, tz: str, offset: str) -> str:
    return (
        "Привет! Я CatCash 🐱 — помогу вести учёт денег.\n\n"
        f"Валюта: {currency}\nЧасовой пояс: {tz} ({offset})\n\nВсё верно?"
    )


BTN_ALL_RIGHT = "✅ Всё верно"
BTN_CHANGE_CURRENCY = "💱 Валюта"
BTN_CHANGE_TIMEZONE = "🕒 Часовой пояс"
ASK_CURRENCY = "Выберите валюту личного бюджета:"
CURRENCY_OTHER = "Другая"
ASK_CURRENCY_CODE = "Напишите трёхбуквенный код валюты, например KZT."
BAD_CURRENCY_CODE = "Не понял код валюты. Нужны три латинские буквы, например KZT."
CURRENCY_LOCKED = "Валюту уже не сменить здесь — используйте /settings."


CHOOSE_TIMEZONE = "Выберите часовой пояс:"
SEND_LOCATION_HINT = "Или отправьте геопозицию — определю пояс по ней."
SEND_LOCATION = "📍 Отправить геопозицию"
LOCATION_UNKNOWN = "Не получилось определить пояс по геопозиции. Выберите из списка."


def onboarding_summary(currency: str, tz: str, offset: str) -> str:
    return f"Валюта: {currency} · Часовой пояс: {tz} ({offset}) ✅"


ONBOARDING_DONE = (
    "Готово! Напишите первую трату прямо сейчас — например, «кофе 250». Можно голосовым 🎤"
)
FIRST_RECORD_TIPS = (
    "Первая запись есть 🎉 Что ещё умею:\n"
    "• +50000 зарплата — доход\n"
    "• голосовое сообщение — тоже запись\n"
    "• «сколько я потратил на кафе в этом месяце?» — вопрос\n"
    "• /budget — бюджет месяца, /settings — лимиты по категориям\n"
    "Исправить или удалить запись — кнопками под ней."
)


def group_confirm(currency: str, tz: str, offset: str) -> str:
    """Онбординг группы (specs/v2 В22): угадано от добавившего бота, кнопками можно сменить."""
    return (
        "Привет! Я CatCash 🐱 — веду общий бюджет этого чата.\n\n"
        f"Валюта: {currency}\nЧасовой пояс: {tz} ({offset})\n\nВсё верно?"
    )


GROUP_DONE = (
    "Готово! Пишите траты прямо сюда — «такси 1200», «продукты 3400 вчера» — или голосовым 🎤\n"
    "Напишите первую трату прямо сейчас! Настройки — /settings."
)

# --- язык (SPEC 16) ---
SWITCH_LANGUAGE = "🇬🇧 Switch to English"  # кнопка на другой язык — подпись на нём
CHOOSE_LANGUAGE = "Выберите язык:"
LANGUAGE_SET = "Готово, говорю по-русски 🐱"
LANGUAGE_CATEGORIES_RENAMED = "Стартовые категории тоже переименовала."
BTN_LANGUAGE = "🌐 Язык"

# нижней клавиатуры больше нет — тем, у кого она осталась, её убираем (SPEC 16)
KEYBOARD_REMOVED = "🐱 Убрала нижние кнопки — все команды теперь в меню «/» слева от поля ввода."

# меню команд Telegram (set_my_commands)
COMMANDS_PRIVATE = (
    ("budget", "Бюджет текущего месяца"),
    ("balance", "Сверить баланс"),
    ("debts", "Кто кому должен"),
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
    ("balance", "Сверить баланс"),
    ("debts", "Кто кому должен"),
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
WAIT = "⏳ Разбор задерживается, запишу чуть позже"
PROGRESS = "⏳ Записываю…"
PROGRESS_VOICE = "🎤 Слушаю…"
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
HOW_MUCH = "Сколько?"
BTN_ANSWER_EXPENSE = "💸 Расход"
BTN_ANSWER_INCOME = "💰 Доход"
BTN_ANSWER_SAVING = "🏦 Накопления"
BTN_ANSWER_DEBT = "🤝 Долг"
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
BALANCE = "Баланс"


# --- сверка баланса (specs/v2 В19) ---
BALANCE_PROMPT = "Сколько денег у вас сейчас — на всех счетах и наличными?"
BALANCE_PLACEHOLDER = "152 000"
BALANCE_BAD_AMOUNT = "Не поняла сумму. Напишите числом, например 152 000."
BALANCE_MATCHES = "Баланс сходится ✅"
BALANCE_NOTE = "сверка баланса"
RECONCILE_CANCELLED = "Сверка отменена — ничего не записала."
BTN_ADJUST_ONLY = "⚖ Просто поправить баланс"
BTN_RECONCILE = "⚖ Сверить баланс"
ADJUSTMENT_NO_EDIT = "Поправку баланса нельзя изменить — удалите её и сверьте баланс заново."


def reconcile_question(current: str, target: str, diff: str, more: bool) -> str:
    if more:
        return (
            f"В боте {current}, у вас {target} — на {diff} больше.\n\n"
            "Если это доход, который не записали, — запишите его доходом.\n"
            "Если нужно, чтобы просто совпал баланс, — поправьте его: в доходах это не появится."
        )
    return (
        f"В боте {current}, у вас {target} — на {diff} меньше.\n\n"
        "Если это трата, которую не записали, — запишите её расходом.\n"
        "Если нужно, чтобы просто совпал баланс, — поправьте его: в расходах это не появится."
    )


def as_income(diff: str) -> str:
    return f"💰 Записать доход {diff}"


def as_expense(diff: str) -> str:
    return f"💸 Записать расход {diff}"


def adjusted(change: str) -> str:
    return f"⚖ Баланс поправлен: {change}"


def edited_by(name: str) -> str:
    return f"✏ изменил(а) {name}"


def deleted_card(name: str) -> str:
    return f"🗑 Удалено — {name}"


def allocation_head(original: str, category: str, month: int, author: str) -> str:
    return f"➕ {original} → {category} на {MONTHS_NOMINATIVE[month - 1]} — {author}"


def allocation_budget(budget: str, balance: str) -> str:
    return f"   Бюджет категории: {budget} · Баланс: {balance}"


def budget_over_balance(value: str) -> str:
    return f"⚠ Бюджет больше баланса на {value}"


def allocation_deleted(name: str) -> str:
    return f"🗑 Добавка отменена — {name}"


def pace_alert(category: str, forecast: str, budget: str) -> str:
    return f"📈 {category}: при текущем темпе к концу месяца выйдет ~{forecast} из {budget}."


def limit_alert(category: str, spent: str, budget: str, pct: int, over: bool) -> str:
    head = f"{category}: потрачено {spent} из {budget} ({pct}%)."
    return f"🔴 Лимит превышен: {head}" if over else f"⚠ {head}"


def alert_hint(suggestion: str, category: str, balance: str) -> str:
    return f"Можно увеличить бюджет: «+{suggestion} {category}». Баланс: {balance}."


# --- /budget, итог месяца, шаблон ---
def budget_head(month: int, period: str, total: str, balance: str) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]} ({period}): {total} · Баланс: {balance}"


def coverage_ok(planned: str) -> str:
    return f"Осталось по плану: {planned} — баланс покрывает ✅"


def coverage_short(value: str) -> str:
    return f"⚠ Баланса не хватает на план: −{value}"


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


def balance(value: str) -> str:
    return f"Баланс: {value}"


SET_BUDGET_HINT = "Задать бюджет по категориям — /settings → Бюджет."


def summary_head(month: int, spent: str, total: str) -> str:
    return f"📊 Итог {MONTHS_GENITIVE[month - 1]}: потрачено {spent} из {total}."


def summary_head_no_budget(month: int, spent: str) -> str:
    return f"📊 Итог {MONTHS_GENITIVE[month - 1]}: потрачено {spent}."


def summary_leftover(leftover: str) -> str:
    return f"Осталось {leftover}."


def summary_overspend(overspend: str) -> str:
    return f"Перерасход {overspend}."


def next_budget(month: int, total: str) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]}: {total} (по шаблону)."


def next_budget_not_set(month: int) -> str:
    return f"Бюджет {MONTHS_GENITIVE[month - 1]} не задан — /settings → Бюджет."


TEMPLATE_EMPTY = "Шаблон бюджета пока пуст."
TEMPLATE_HEAD = "Шаблон бюджета (уже действует в этом месяце):"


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
    name: str,
    base: str,
    tz: str,
    month_start_day: int,
    alerts: list[int],
    weekly: bool,
    reminder: str | None = None,
) -> str:
    thresholds = ", ".join(f"{t}%" for t in alerts) or "выключены"
    return (
        f"Настройки — {name}\n"
        f"Валюта: {base}\n"
        f"Часовой пояс: {tz}\n"
        f"День начала месяца: {month_start_day}\n"
        f"Алерты: {thresholds}\n"
        f"Еженедельный отчёт: {'вкл' if weekly else 'выкл'}\n"
        f"Напоминание: {reminder or 'выкл'}\n"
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
    "Шаблон заменит текущий и сразу применится к этому месяцу. "
    "Очистить шаблон — «очистить»."
)
TEMPLATE_PLACEHOLDER = "Продукты 40000"
BUDGET_SUGGEST_HEAD = "📊 Бюджет по вашим тратам — в среднем за месяц:"
BUDGET_SUGGEST_ASK = "Сохранить как бюджет? Он сразу начнёт действовать в этом месяце."
BTN_SAVE_BUDGET = "✅ Сохранить"
BTN_EDIT_BUDGET = "✏ Изменить"
BUDGET_SUGGEST_GONE = "Предложение уже неактуально."
BUDGET_SUGGEST_LATER = "Хорошо, месяц не предлагаю. Бюджет можно задать в /settings."
TEMPLATE_EDIT_PROMPT = (
    "Поправьте шаблон и пришлите ответом на это сообщение — по строке на категорию:"
)
TEMPLATE_CLEARED = "Шаблон бюджета очищен — бюджета по категориям больше нет."
TEMPLATE_NOTHING = (
    "Не нашёл ни одной категории с суммой. Формат: «Продукты 40000», по строке на категорию."
)


def category_left(category: str, left: str, budget: str) -> str:
    return f"{category}: осталось {left} из {budget}"


def category_over(category: str, over: str, budget: str) -> str:
    return f"{category}: перерасход {over} (бюджет {budget})"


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
BTN_ADD_FUND = "➕ Фонд накоплений"
BTN_RENAME = "✏ Переименовать"
BTN_ARCHIVE = "🗄 В архив"
BTN_BACK = "↩ Назад"
CHOOSE_MONTH_DAY = "С какого числа начинается бюджетный месяц? Изменение действует сразу."
CHOOSE_CATEGORY = "Выберите категорию:"
ASK_CATEGORY_NAME = "Напишите название новой категории, можно с эмодзи: «🐱 Кот»"
ASK_CATEGORY_RENAME = "Напишите новое название, можно с эмодзи: «🐱 Кот»"
CATEGORY_PLACEHOLDER = "🐱 Кот"
ASK_ALERTS = "Пришлите пороги в процентах через запятую, например «80, 100». Без алертов — «нет»."


def timezone_set(tz: str, period: str) -> str:
    return f"Часовой пояс: {tz}. Текущий бюджетный месяц: {period}."


def month_day_set(day: int, period: str) -> str:
    return f"День начала месяца: {day}. Текущий бюджетный месяц: {period}, дальше — с {day}-го."


def categories_list(
    expense: list[str], income: list[str], archived: int, savings: list[str] | None = None
) -> str:
    text = "Категории расходов:\n" + "\n".join(expense)
    text += "\n\nКатегории доходов:\n" + "\n".join(income)
    if savings:
        text += "\n\nФонды накоплений:\n" + "\n".join(savings)
    if archived:
        text += f"\n\nВ архиве: {archived}"
    return text


def category_added(label: str) -> str:
    return f"Добавила категорию {label}"


def category_renamed(label: str) -> str:
    return f"Теперь категория называется {label}"


BTN_FROM_CATALOG = "📚 Из каталога"
CHOOSE_FROM_CATALOG = "Какую категорию включить?"
CATALOG_EMPTY = "В каталоге больше нет категорий."
BTN_ENABLE_CATEGORY = "✅ Включить"
BTN_NO_THANKS = "Не надо"


def suggest_category(label: str) -> str:
    """Строка карточки: модель выбрала скрытую категорию каталога (specs/v2 В9)."""
    return f"💡 Похоже на {label} — включить категорию?"


def category_enabled(label: str) -> str:
    return f"{label} включена."


def category_archived(label: str) -> str:
    return f"Категория {label} — в архиве. Старые записи остаются в ней."


def alerts_set(values: list[int]) -> str:
    if not values:
        return "Алерты выключены."
    return "Алерты: " + ", ".join(f"{v}%" for v in values)


BTN_REMINDER = "🔔 Напоминание"
BTN_OFF = "Выкл"
CHOOSE_REMINDER = "Во сколько напоминать, если за день ничего не записано?"
REMINDER_TEXT = "Сегодня ничего не записано — были траты?"


def reminder_set(at: str | None) -> str:
    return (
        f"Напоминание: каждый вечер в {at}, если за день нет записей."
        if at
        else ("Напоминание выключено.")
    )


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


# --- накопления (specs/v2 В5) ---
NO_FUNDS = "Нет фондов накоплений — добавьте в /settings → Категории."


def saving_out(original: str, fund: str) -> str:
    return f"🏦 {original} → {fund}"


def saving_in(original: str, fund: str) -> str:
    return f"🏦 {original} ← {fund}"


def saving_interest(value: str, category: str) -> str:
    return f"+ {value} сверх фонда — доход {category}"


def fund_line(fund: str, balance: str) -> str:
    return f"В фонде: {fund} · Баланс: {balance}"


def funds(items: str) -> str:
    return f"Накопления: {items}"


NO_SAVINGS = "Накоплений пока нет. Отложить можно сообщением: «отложила 5000 в подушку»."


def savings_total(value: str) -> str:
    return f"🏦 Накопления: {value}"


def balance_answer(value: str) -> str:
    return f"💰 Баланс: {value}"


def transfer(original: str, source: str, target: str) -> str:
    return f"🔁 {original}: {source} → {target}"


def fund_short(fund: str, available: str) -> str:
    return f"В фонде {fund} только {available} — перенести больше нельзя."


# --- долги (specs/v2 В6) ---
DEBT_WHO = "С кем долг?"
DEBT_DIRECTION = "Вы дали в долг или взяли?"
NO_DEBTS = "Долгов нет"
EDIT_BY_REPLY = "Ответьте на карточку исправлением, например: «не 5000, а 3000»."


def debt_lent(original: str) -> str:
    return f"🤝 Дали в долг {original}"


def debt_repaid_to_me(original: str) -> str:
    return f"🤝 Вам вернули {original}"


def debt_borrowed(original: str) -> str:
    return f"🤝 Взяли в долг {original}"


def debt_repaid_by_me(original: str) -> str:
    return f"🤝 Вернули долг {original}"


def owes_you(name: str, value: str) -> str:
    return f"{name}: должны вам {value}"


def you_owe(name: str, value: str) -> str:
    return f"{name}: вы должны {value}"


def settled(name: str) -> str:
    return f"{name}: в расчёте ✅"


def owed_to_you(items: str) -> str:
    return f"Вам должны: {items}"


def you_owe_list(items: str) -> str:
    return f"Вы должны: {items}"


# --- меню правки карточки (specs/v2 В7) ---
BTN_EDIT_TYPE = "Тип"
BTN_EDIT_CATEGORY = "Категория"
BTN_EDIT_AMOUNT = "Сумма"
BTN_EDIT_CURRENCY = "Валюта"
BTN_DONE = "↩ Готово"
BTN_BACK_EDIT = "↩ Назад"
BTN_NEW_CATEGORY = "➕ Новая категория"
BTN_TO_BUDGET = "➕ В бюджет категории"
BTN_OTHER_CURRENCY = "Другая"
ASK_NEW_AMOUNT = "Новая сумма?"
ASK_NEW_CURRENCY = "Код валюты из трёх букв, например USD"
BAD_AMOUNT = "Не поняла сумму. Напишите числом, например 1100 или 100+50."
DEBT_NAME_PLACEHOLDER = "Саня"
CANNOT_TO_BUDGET = "Эту запись нельзя превратить в добавку."
