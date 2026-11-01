"""Шаблоны промптов (SPEC 7.3, 7.6)."""

import json
from collections.abc import Sequence
from datetime import date
from typing import Any

WEEKDAYS_RU = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")

RULES = """Правила:
1. expense — трата: сумма и на что. Категорию выбери из списка; если подходящей нет — {default}.
2. income — доход: сообщение начинается с «+» и после суммы нет слова, обозначающего категорию расходов
   («+50000», «+50000 зарплата», «+1000$ премия»). Категорию дохода выбери из списка категорий доходов;
   если подходящей нет — последняя в списке. Слово после суммы — note.
   Доход без «+» тоже возможен: «зарплата 50000», «вернули долг 2000».
3. allocate — «+сумма категория»: «+2000 еда», «+500 на транспорт». Категорию выбери из списка.
4. question — вопрос о тратах или доходах. Заполни query; даты периода — местные.
5. unclear — нет суммы или смысл неясен. Заполни clarification одним коротким вопросом.
6. Если в сообщении больше одной траты — multiple_records=true, остальные поля по первой.
7. currency — ISO 4217. «руб», «₽» → RUB; «$», «доллар», «бакс» → USD; «€», «евро» → EUR;
   «лари» → GEL; «драм» → AMD; «тенге» → KZT. Не указана — null.
   Если валюта названа словом, сокращением или знаком, которых нет в этом списке, всё равно верни её код ISO 4217
   («тугрик» → MNT, «юань» → CNY, «бат» → THB, «лира» → TRY, «бел. рубль» → BYN).
   Если валюта в тексте не названа совсем — null, даже если сумма похожа на базовую валюту.
8. date — только если в тексте есть указание на день: «вчера», «позавчера», «в пятницу»
   (ближайшая прошедшая), «13 октября», «13.10». Дата без года — ближайшая прошедшая.
   Нет указания — null.
9. note — 1–3 слова о сути траты в именительном падеже, без суммы и даты,
   на языке сообщения пользователя."""

# Ввод — на любом языке, а всё, что модель пишет человеку, — на языке спейса (SPEC 16).
LANGUAGE_RULE = {
    "ru": "Сообщения могут быть на любом языке. clarification пиши строго по-русски.",
    "en": "Сообщения могут быть на любом языке. clarification пиши строго по-английски "
    "(in English).",
}


def _rules(default_category: str, language: str) -> str:
    return RULES.replace("{default}", f"«{default_category}»") + "\n" + LANGUAGE_RULE[language]


def _header(
    today: date,
    tz: str,
    base_currency: str,
    categories: list[str],
    members: list[str],
    income_categories: list[str],
) -> str:
    return (
        "Ты разбираешь сообщения в чате учёта денег. Каждое сообщение — про деньги.\n"
        f"Сегодня {today.isoformat()} ({WEEKDAYS_RU[today.weekday()]}), часовой пояс {tz}. "
        f"Базовая валюта {base_currency}.\n"
        f"Категории расходов: {', '.join(categories)}.\n"
        f"Категории доходов: {', '.join(income_categories)}.\n"
        f"Участники: {', '.join(members)}.\n"
    )


def system_instruction(
    *,
    today: date,
    tz: str,
    base_currency: str,
    categories: list[str],
    members: list[str],
    income_categories: list[str],
    default_category: str,
    language: str,
) -> str:
    return (
        _header(today, tz, base_currency, categories, members, income_categories)
        + "\n"
        + _rules(default_category, language)
    )


def correction_instruction(
    *,
    today: date,
    tz: str,
    base_currency: str,
    categories: list[str],
    members: list[str],
    income_categories: list[str],
    default_category: str,
    language: str,
    record: dict[str, Any],
) -> str:
    return (
        _header(today, tz, base_currency, categories, members, income_categories)
        + "\nПользователь исправляет уже сохранённую запись. Текущие значения записи:\n"
        + json.dumps(record, ensure_ascii=False, default=str)
        + "\n\nВерни запись целиком с учётом исправления: поля, которые пользователь не менял, "
        "перенеси из текущей записи без изменений. intent оставь прежним "
        "(expense или income), если пользователь явно не превращает трату в доход или наоборот. "
        "multiple_records=false, query=null.\n\n" + _rules(default_category, language)
    )


def split_instruction(
    *,
    today: date,
    tz: str,
    base_currency: str,
    categories: list[str],
    members: list[str],
    income_categories: list[str],
    default_category: str,
    language: str,
) -> str:
    return (
        _header(today, tz, base_currency, categories, members, income_categories)
        + "\nВ сообщении несколько записей о деньгах. Верни каждую отдельным элементом records "
        "(не больше 10), в порядке, в каком они идут в тексте. intent каждого — expense, "
        "income или allocate; общие для всех слова (дата, валюта) применяй к каждой записи.\n\n"
        + _rules(default_category, language)
    )


def dialog_instruction(dialog: Sequence[tuple[str, str]]) -> str:
    """Сообщение — ответ на переспрос: модель видит прежние сообщения и свои вопросы (SPEC 8.3)."""
    if not dialog:
        return ""
    lines = "\n".join(
        f"Пользователь: {json.dumps(text, ensure_ascii=False)}\n"
        f"Ты переспросил: {json.dumps(question, ensure_ascii=False)}"
        for text, question in dialog
    )
    return (
        "\n\nНовое сообщение — ответ на твой уточняющий вопрос. Предыдущие сообщения:\n"
        + lines
        + "\nРазбери исходное сообщение с учётом всех ответов и верни одну итоговую запись: "
        "новое сообщение дополняет или исправляет прежние («да», «нет», сумма, валюта, "
        "категория, дата). Если новое сообщение не отвечает на вопрос, а само по себе — "
        "отдельная запись или вопрос, разбери только его."
    )


VOICE_TASK = (
    "Это голосовое сообщение. Сначала дословно расшифруй его в transcript (на языке оригинала, "
    "числа — цифрами), затем разбери расшифровку по правилам ниже, как обычный текст."
)
VOICE_USER_TEXT = "Голосовое сообщение во вложении."
