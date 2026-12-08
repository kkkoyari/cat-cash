"""Пост-обработка ответа модели (SPEC 7.4) на эталонных примерах 7.5."""

import dataclasses
from datetime import date
from decimal import Decimal

import pytest

from catcash.i18n import ru as texts
from catcash.i18n.ru import CATEGORY_NAMES as RU_NAMES
from catcash.llm import parser, prompts
from catcash.llm.schemas import ParsedMessage, response_schema
from catcash.services.spaces import DEFAULT_CATEGORIES, DEFAULT_INCOME_CATEGORIES

CATEGORIES = [RU_NAMES[key] for key, _, _ in DEFAULT_CATEGORIES]
INCOME = [RU_NAMES[key] for key, _, _ in DEFAULT_INCOME_CATEGORIES]
CTX = parser.ParseContext(
    today=date(2026, 10, 21),
    timezone="Europe/Moscow",
    base_currency="RUB",
    categories=CATEGORIES,
    default_category="Другое",
    income_categories=INCOME,
    default_income_category="Прочие доходы",
)


def parsed(**data) -> ParsedMessage:
    return ParsedMessage.model_validate({"multiple_records": False} | data)


# Ответы модели на строки 7.5 → ожидаемый итог пост-обработки
GOLDEN = [
    ("такси 1200", dict(intent="expense", amount=1200, category="Транспорт", note="такси"),
     ("record", Decimal("1200.00"), None, "Транспорт", None)),
    ("такси 1200 вчера", dict(intent="expense", amount=1200, category="Транспорт", note="такси",
                              date="2026-10-20"),
     ("record", Decimal("1200.00"), None, "Транспорт", date(2026, 10, 20))),
    ("пятёрочка 2400 в пятницу", dict(intent="expense", amount=2400, category="Продукты",
                                      note="пятёрочка", date="2026-10-16"),
     ("record", Decimal("2400.00"), None, "Продукты", date(2026, 10, 16))),
    ("+50000", dict(intent="income", amount=50000),
     ("record", Decimal("50000.00"), None, "Прочие доходы", None)),
    ("+50000 зарплата", dict(intent="income", amount=50000, category="Зарплата"),
     ("record", Decimal("50000.00"), None, "Зарплата", None)),
    ("вернули долг 2000", dict(intent="debt", amount=2000, direction="in"),
     ("unclear", Decimal("2000.00"), None, None, None)),  # с кем долг — переспрос
    ("+2000 еда", dict(intent="allocate", amount=2000, category="Продукты"),
     ("allocation", Decimal("2000.00"), None, "Продукты", None)),
    ("кофе", dict(intent="unclear", clarification="Сколько стоил кофе?"),
     ("unclear", None, None, None, None)),
]  # fmt: skip


@pytest.mark.parametrize(("text", "model", "expected"), GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden_postprocess(text, model, expected):
    outcome = parser.postprocess(parsed(**model), CTX)
    kind, amount, currency, category, day = expected
    assert outcome.kind == kind
    if kind != "unclear":
        p = outcome.parsed
        assert (p.amount, p.currency, p.category, p.date) == (amount, currency, category, day)


def test_unclear_uses_model_clarification():
    outcome = parser.postprocess(parsed(intent="unclear", clarification="Сколько?"), CTX)
    assert outcome.reply == "Сколько?"


def test_multiple_records():
    outcome = parser.postprocess(
        parsed(intent="expense", amount=80, category="Продукты", multiple_records=True), CTX
    )
    assert (outcome.kind, outcome.reply) == ("multiple", texts.MULTIPLE)


@pytest.mark.parametrize("amount", [None, 0, -5])
def test_missing_amount(amount):
    outcome = parser.postprocess(parsed(intent="expense", amount=amount, category="Дом"), CTX)
    assert (outcome.kind, outcome.reply) == ("unclear", texts.NO_AMOUNT)


def test_amount_limit_and_rounding():
    too_big = parser.postprocess(parsed(intent="expense", amount=10_000_001), CTX)
    assert too_big.reply == texts.TOO_BIG
    ok = parser.postprocess(parsed(intent="expense", amount=Decimal("10.005")), CTX)
    assert ok.parsed.amount == Decimal("10.01")


def test_expense_without_or_with_unknown_category_goes_to_default():
    for category in (None, "Космос"):
        outcome = parser.postprocess(parsed(intent="expense", amount=100, category=category), CTX)
        assert outcome.parsed.category == "Другое"


def test_category_matched_case_insensitively():
    outcome = parser.postprocess(parsed(intent="expense", amount=100, category="транспорт"), CTX)
    assert outcome.parsed.category == "Транспорт"


def test_income_category_must_be_income_kind():
    # расходная категория у дохода — заменяется доходной по умолчанию
    outcome = parser.postprocess(parsed(intent="income", amount=100, category="Дом"), CTX)
    assert (outcome.kind, outcome.parsed.category) == ("record", "Прочие доходы")
    # и наоборот: доходная у расхода — «Другое»
    outcome = parser.postprocess(parsed(intent="expense", amount=100, category="Зарплата"), CTX)
    assert outcome.parsed.category == "Другое"


def test_allocate_without_category():
    outcome = parser.postprocess(parsed(intent="allocate", amount=100), CTX)
    assert outcome.reply == texts.WHICH_CATEGORY


def test_currency_checked_against_rates():
    ctx = parser.ParseContext(**{**CTX.__dict__, "supported_currencies": frozenset({"USD", "GEL"})})
    gel = parser.postprocess(parsed(intent="expense", amount=50, currency="gel"), ctx)
    assert (gel.kind, gel.parsed.currency) == ("record", "GEL")
    unknown = parser.postprocess(parsed(intent="expense", amount=5, currency="XYZ"), ctx)
    assert unknown.reply == "Не знаю валюту XYZ"
    # базовая валюта не требует курсов
    rub = parser.postprocess(parsed(intent="expense", amount=50, currency="rub"), CTX)
    assert (rub.kind, rub.parsed.currency) == ("record", "RUB")


def test_no_rates_loaded_yet():
    outcome = parser.postprocess(parsed(intent="expense", amount=50, currency="USD"), CTX)
    assert outcome.reply == "Не знаю валюту USD"


def test_dates_in_future_and_older_than_a_year():
    future = parser.postprocess(parsed(intent="expense", amount=1, date="2026-10-22"), CTX)
    assert future.kind == "unclear" and "ещё не наступила" in future.reply
    old = parser.postprocess(parsed(intent="expense", amount=1, date="2025-10-20"), CTX)
    assert old.reply == texts.TOO_OLD
    year = parser.postprocess(parsed(intent="expense", amount=1, date="2025-10-21"), CTX)
    assert year.kind == "record"


def test_response_schema_has_category_enum():
    schema = response_schema(CATEGORIES + INCOME, ["Герман"])
    category = schema["properties"]["category"]["anyOf"][0]
    assert category["enum"] == CATEGORIES + INCOME
    assert set(schema["required"]) == set(schema["properties"])


def test_dialog_instruction():
    assert prompts.dialog_instruction(()) == ""
    dialog = (parser.Turn("кофе", "Сколько стоил кофе?"), parser.Turn('"300"', "В какой валюте?"))
    text = prompts.dialog_instruction(dialog)
    assert text.index('Пользователь: "кофе"') < text.index('Ты переспросил: "Сколько стоил кофе?"')
    assert 'Пользователь: "\\"300\\""' in text  # кавычки в тексте пользователя экранируются
    assert "разбери только его" in text


def test_missing_amount_with_known_purpose_asks_only_how_much():
    outcome = parser.postprocess(parsed(intent="expense", note="кофе", category="Кафе"), CTX)
    assert (outcome.kind, outcome.reply) == ("unclear", texts.HOW_MUCH)
    assert outcome.parsed.clarification_kind == "amount"


FUNDS_CTX = dataclasses.replace(
    CTX,
    savings_categories=["Подушка безопасности", "Инвестиции"],
    default_savings_category="Инвестиции",
)


def test_saving_defaults_fund_and_direction():
    outcome = parser.postprocess(parsed(intent="saving", amount=5000), FUNDS_CTX)
    assert outcome.kind == "record"
    assert (outcome.parsed.category, outcome.parsed.direction) == ("Инвестиции", "out")
    named = parser.postprocess(
        parsed(intent="saving", amount=5000, category="подушка безопасности", direction="in"),
        FUNDS_CTX,
    )
    assert (named.parsed.category, named.parsed.direction) == ("Подушка безопасности", "in")


def test_debt_needs_name_and_direction():
    no_name = parser.postprocess(parsed(intent="debt", amount=500, direction="out"), CTX)
    assert (no_name.kind, no_name.reply) == ("unclear", texts.DEBT_WHO)
    no_dir = parser.postprocess(parsed(intent="debt", amount=500, counterparty="Саня"), CTX)
    assert (no_dir.kind, no_dir.reply) == ("unclear", texts.DEBT_DIRECTION)
    ok = parser.postprocess(
        parsed(intent="debt", amount=500, counterparty=" Саня ", direction="out",
               category="Продукты"),
        CTX,
    )  # fmt: skip
    assert (ok.kind, ok.parsed.counterparty, ok.parsed.category) == ("record", "Саня", None)


def test_expense_drops_direction_and_counterparty():
    outcome = parser.postprocess(
        parsed(intent="expense", amount=100, direction="out", counterparty="Саня"), CTX
    )
    assert (outcome.parsed.direction, outcome.parsed.counterparty) == (None, None)


def test_set_balance_allows_zero_and_asks_amount():
    assert parser.postprocess(parsed(intent="set_balance", amount=0), CTX).kind == "set_balance"
    missing = parser.postprocess(parsed(intent="set_balance"), CTX)
    assert (missing.kind, missing.reply) == ("unclear", texts.HOW_MUCH)


def test_set_balance_in_several_currencies_is_one_reconciliation():
    """«60 рублей + 200 баксов + 200 египетских фунтов» — одна сверка, а не несколько записей."""
    ctx = dataclasses.replace(CTX, supported_currencies=frozenset({"USD"}))
    outcome = parser.postprocess(
        parsed(intent="set_balance", multiple_records=True, balance_parts=[
            {"amount": 60, "currency": "rub"}, {"amount": 200, "currency": "USD"},
            {"amount": 200.5, "currency": None},
        ]),
        ctx,
    )  # fmt: skip
    assert outcome.kind == "set_balance"
    assert [(p.amount, p.currency) for p in outcome.parsed.balance_parts] == [
        (Decimal("60.00"), "RUB"), (Decimal("200.00"), "USD"), (Decimal("200.50"), None),
    ]  # fmt: skip
    single = parser.postprocess(parsed(intent="set_balance", amount=500, currency="usd"), ctx)
    assert [(p.amount, p.currency) for p in single.parsed.balance_parts] == [
        (Decimal("500.00"), "USD")
    ]
    unknown = parser.postprocess(
        parsed(intent="set_balance", balance_parts=[{"amount": 5, "currency": "XYZ"}]), ctx
    )
    assert (unknown.kind, unknown.reply) == ("unclear", texts.unknown_currency("XYZ"))


# --- каталог категорий (specs/v2 В9) ---
CATALOG_CTX = dataclasses.replace(CTX, hidden_categories=["Питомцы", "Дети"])


def test_hidden_category_goes_to_best_active_and_is_suggested():
    outcome = parser.postprocess(
        parsed(intent="expense", amount=900, category="Питомцы", note="корм",
               category_candidates=["Продукты", "Другое"]),
        CATALOG_CTX,
    )  # fmt: skip
    assert (outcome.kind, outcome.parsed.category, outcome.suggest) == (
        "record", "Продукты", "Питомцы",
    )  # fmt: skip
    no_candidates = parser.postprocess(
        parsed(intent="expense", amount=900, category="питомцы"), CATALOG_CTX
    )
    assert (no_candidates.parsed.category, no_candidates.suggest) == ("Другое", "Питомцы")


def test_active_category_is_not_suggested_and_memory_wins():
    plain = parser.postprocess(
        parsed(intent="expense", amount=300, category="Продукты"), CATALOG_CTX
    )
    assert plain.suggest is None
    remembered = dataclasses.replace(
        CATALOG_CTX, hints=(parser.Hint("корм", "expense", "Продукты"),)
    )
    outcome = parser.postprocess(
        parsed(intent="expense", amount=900, category="Питомцы", note="корм"), remembered
    )
    assert (outcome.parsed.category, outcome.suggest) == ("Продукты", None)


def test_hidden_categories_are_in_schema_and_prompt():
    assert "Питомцы" in CATALOG_CTX.all_categories
    system = prompts.system_instruction(**CATALOG_CTX.prompt_args())
    assert "Скрытые категории расходов: Питомцы, Дети." in system
    assert "Скрытые" not in prompts.system_instruction(**CTX.prompt_args())


FUNDS = dataclasses.replace(
    CTX,
    savings_categories=["Подушка безопасности", "Накопления", "Инвестиции"],
    default_savings_category="Инвестиции",
)


def test_transfer_between_funds():
    """«перенеси 200 из накоплений в подушку» (specs/v2 В21)."""
    out = parser.postprocess(
        parsed(intent="saving", amount=200, category="подушка безопасности",
               from_category="Накопления"),
        FUNDS,
    )  # fmt: skip
    assert (out.kind, out.parsed.category, out.parsed.from_category, out.parsed.direction) == (
        "record", "Подушка безопасности", "Накопления", "out",
    )  # fmt: skip


def test_only_source_fund_is_withdrawal():
    out = parser.postprocess(
        parsed(intent="saving", amount=200, from_category="Накопления", direction="out"), FUNDS
    )
    assert (out.parsed.category, out.parsed.from_category, out.parsed.direction) == (
        "Накопления", None, "in",
    )  # fmt: skip


def test_from_category_only_for_saving():
    out = parser.postprocess(
        parsed(intent="expense", amount=200, category="Транспорт", from_category="Накопления"),
        FUNDS,
    )
    assert out.parsed.from_category is None


def test_prompt_has_saving_debt_and_question_rules():
    """Правила SPEC 7.3 п. 11–14 есть в промпте: без них долги уходили в доход и подарки."""
    system = prompts.system_instruction(**CTX.prompt_args())
    for rule in ("11. saving", "12. debt", "13. Если непонятно", "14. Сумма выражением",
                 "balance —", "budget —", "savings —", "debts —"):  # fmt: skip
        assert rule in system
    assert "вернули долг 2000» без" not in system
    schema = response_schema(CATEGORIES, [])
    assert {"balance", "budget", "savings"} <= set(
        schema["properties"]["query"]["anyOf"][0]["properties"]["metric"]["enum"]
    )
    assert "from_category" in schema["properties"]
