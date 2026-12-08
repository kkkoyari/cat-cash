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
   Доход без «+» тоже возможен: «зарплата 50000», «премия 20000», «кэшбэк 300».
   «добавь в баланс 200», «пополнил баланс 200», «+200 на баланс» — тоже доход: баланс не категория.
3. allocate — «+сумма категория»: «+2000 еда», «+500 на транспорт». Категорию выбери из списка.
4. question — вопрос. Заполни query; даты периода — местные. query.metric:
   sum / list / count — сумма, список или число трат или доходов («сколько я потратила на еду»,
   «покажи мои расходы», «сколько было доходов в ноябре»);
   balance — сколько денег всего («какой у меня баланс», «сколько у меня денег»);
   budget — бюджет месяца («какой у меня бюджет», «сколько осталось по бюджету»);
   savings — накопления и фонды («покажи накопления», «сколько в подушке»);
   debts — долги («кто мне должен», «кому я должна»).
5. unclear — нет суммы или смысл неясен. clarification — один короткий вопрос (до 6 слов) только
   о том, чего не хватает: понятно, на что, но нет суммы — «Сколько?».
   clarification_kind: amount — нет суммы; type — непонятно, расход это или доход; category —
   непонятно, к какой категории; other — всё остальное. Для category перечисли в
   category_candidates до 6 подходящих категорий из списка, самые вероятные первыми.
   Если intent не unclear — clarification_kind и category_candidates null (кроме скрытой
   категории расходов).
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
   на языке сообщения пользователя.
10. set_balance — человек сообщает, сколько у него денег всего сейчас, а не трату или доход:
   «баланс 152000», «у меня 152 000», «на счетах 152к», «всего денег 3000$». amount — эта сумма
   (может быть 0), currency — если названа. «пополнил баланс 200» — это income, не set_balance.
   Сумм несколько — на разных картах, наличными, в разных валютах («60 рублей + 200 баксов +
   200 египетских фунтов», «на карте 50к, наличными 300$»): это одна сверка, не несколько записей
   (multiple_records = false). balance_parts — каждая сумма отдельно со своей валютой (ISO 4217,
   не названа — null), amount и currency — null. Одна сумма — balance_parts null.
   В остальных intent balance_parts — null.
11. saving — деньги отложены в фонд или забраны из него (не расход и не доход). direction: out —
   положить («отложил 10000», «10000 в подушку»), in — забрать («снял 3000 с накоплений»).
   category — фонд из списка; не назван — null. Перенос из одного фонда в другой («перенеси 200
   из накоплений в подушку») — тоже saving: category — куда, from_category — откуда, direction out.
   В остальных случаях from_category null.
12. debt — деньги в долг. direction: out — ушли от меня («одолжил Сане 20$», «вернул маме 5000»),
   in — пришли ко мне («Саня вернул 20$», «занял у мамы 10000», «вернули долг 2000»).
   counterparty — с кем, в именительном падеже; известное имя — как в списке; не назван — null.
   category — null. Долг — не подарок и не расход.
13. Если непонятно, что это — доход, долг или возврат долга («500 от Алекса», «Маша 3000»), —
   unclear, clarification_kind type, clarification «Это доход или долг?».
14. Сумма выражением («400+50», «400 плюс 50», «3 по 200») — amount = результат, одна запись."""

# Ввод — на любом языке; переспрос — на языке сообщения (ru/en), иначе на языке спейса
# (SPEC 16, specs/v2.md В10).
LANGUAGE_RULE = {
    "ru": "Сообщения могут быть на любом языке. clarification пиши на языке сообщения "
    "пользователя, если это русский или английский, иначе — по-русски.",
    "en": "Сообщения могут быть на любом языке. clarification пиши на языке сообщения "
    "пользователя, если это русский или английский, иначе — по-английски (in English).",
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
    savings_categories: Sequence[str] = (),
    counterparties: Sequence[str] = (),
    hidden_categories: Sequence[str] = (),
) -> str:
    return (
        "Ты разбираешь сообщения в чате учёта денег. Каждое сообщение — про деньги.\n"
        f"Сегодня {today.isoformat()} ({WEEKDAYS_RU[today.weekday()]}), часовой пояс {tz}. "
        f"Базовая валюта {base_currency}.\n"
        f"Категории расходов: {', '.join(categories)}.\n"
        f"Категории доходов: {', '.join(income_categories)}.\n"
        f"Фонды накоплений: {', '.join(savings_categories)}.\n"
        f"Участники: {', '.join(members)}.\n"
        f"Известные должники и кредиторы: {', '.join(counterparties) or 'нет'}.\n"
        + (
            f"Скрытые категории расходов: {', '.join(hidden_categories)}. Скрытую выбирай, только "
            "если трата явно про неё, а обычные не подходят; тогда в category_candidates первой "
            "укажи лучшую обычную категорию.\n"
            if hidden_categories
            else ""
        )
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
    savings_categories: Sequence[str] = (),
    counterparties: Sequence[str] = (),
    hidden_categories: Sequence[str] = (),
) -> str:
    return (
        _header(
            today,
            tz,
            base_currency,
            categories,
            members,
            income_categories,
            savings_categories,
            counterparties,
            hidden_categories,
        )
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
    savings_categories: Sequence[str] = (),
    counterparties: Sequence[str] = (),
    hidden_categories: Sequence[str] = (),
) -> str:
    return (
        _header(
            today,
            tz,
            base_currency,
            categories,
            members,
            income_categories,
            savings_categories,
            counterparties,
            hidden_categories,
        )
        + "\nПользователь исправляет уже сохранённую запись. Текущие значения записи:\n"
        + json.dumps(record, ensure_ascii=False, default=str)
        + "\n\nВерни запись целиком с учётом исправления: поля, которые пользователь не менял, "
        "перенеси из текущей записи без изменений. intent оставь прежним, "
        "если пользователь явно не превращает трату в доход или наоборот. "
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
    savings_categories: Sequence[str] = (),
    counterparties: Sequence[str] = (),
    hidden_categories: Sequence[str] = (),
) -> str:
    return (
        _header(
            today,
            tz,
            base_currency,
            categories,
            members,
            income_categories,
            savings_categories,
            counterparties,
            hidden_categories,
        )
        + "\nВ сообщении несколько записей о деньгах. Верни каждую отдельным элементом records "
        "(не больше 10), в порядке, в каком они идут в тексте. intent каждого — expense, "
        "income или allocate; общие для всех слова (дата, валюта) применяй к каждой записи.\n\n"
        + _rules(default_category, language)
    )


def memory_instruction(hints: Sequence[Any], aliases: dict[str, str]) -> str:
    """Память спейса (specs/v2 В8): как здесь поправляли записи и валюты."""
    parts = []
    if hints:
        items = "; ".join(
            f"«{h.key}» → {h.intent}" + (f", {h.category}" if h.category else "") for h in hints
        )
        parts.append(f"Подсказки этого чата (так здесь поправляли записи): {items}.")
    if aliases:
        items = "; ".join(f"{a} здесь означает {b}" for a, b in aliases.items())
        parts.append(f"Валюты этого чата: {items} — если код валюты не написан явно.")
    return "\n\n" + "\n".join(parts) if parts else ""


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
