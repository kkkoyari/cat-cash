"""Все пользовательские строки бота."""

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
    "/set_topic — в группе с топиками: вести учёт в этом топике"
)

START_AGAIN = f"Личный бюджет уже настроен.\n\n{HELP}"

ASK_CURRENCY = "Привет! Я CatCash — помогу вести учёт денег.\n\nВыберите валюту личного бюджета:"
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
    "Бюджет по категориям можно задать в /settings — это необязательно."
)

GROUP_WELCOME = (
    "Привет! Я CatCash — буду вести общий бюджет этого чата.\n\n"
    f"{RECORD_EXAMPLES}\n\n"
    "Валюта, часовой пояс и бюджет по категориям — в /settings.\n\n"
    "Важно: чтобы я видел сообщения в группе, у бота должен быть выключен privacy mode "
    "(@BotFather → /setprivacy → Disable). Если бота добавили до выключения — "
    "удалите его из группы и добавьте заново."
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


def unknown_currency(code: str) -> str:
    return f"Не знаю валюту {code}"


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
        f"Еженедельный отчёт: {'вкл' if weekly else 'выкл'}"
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


# --- бюджет ---
BTN_BUDGET = "📋 Бюджет"
TEMPLATE_PROMPT = (
    "Пришлите новый шаблон ответом на это сообщение — по строке на категорию:\n"
    "Продукты 40000\n"
    "Транспорт 10000\n"
    "Он заменит текущий и начнёт действовать со следующего месяца. "
    "Очистить шаблон — «очистить»."
)
TEMPLATE_CLEARED = "Шаблон бюджета очищен — со следующего месяца бюджета по категориям не будет."
TEMPLATE_NOTHING = (
    "Не нашёл ни одной категории с суммой. Формат: «Продукты 40000», по строке на категорию."
)


def template_errors(lines: list[str]) -> str:
    return "Не понял строки (нет такой категории или суммы):\n" + "\n".join(f"• {x}" for x in lines)


# --- отчёты ---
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


# --- остальные пункты /settings ---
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


def split_problem(note: str | None, amount, reason: str) -> str:
    what = " ".join(str(x) for x in (note, amount) if x) or "запись"
    return f"• {what}: {reason}"


def split_not_saved(lines: list[str]) -> str:
    return "Не записала:\n" + "\n".join(lines)


VOICE_PLACEHOLDER = "🎤 голосовое"
VOICE_TOO_LONG = "Голосовое длиннее минуты — запишите, пожалуйста, покороче."

RATE_LIMITED = "Слишком много сообщений подряд — подождите минуту. Пока пропускаю их без записи."
