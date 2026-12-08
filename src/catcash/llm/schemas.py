"""Схема ответа модели (SPEC 7.2).

Pydantic-модели валидируют ответ; JSON Schema для Gemini собирается вручную, чтобы подставить
enum категорий и участников спейса при каждом вызове.
"""

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Intent = Literal[
    "expense", "income", "saving", "debt", "allocate", "question", "set_balance", "unclear"
]
ClarificationKind = Literal["amount", "type", "category", "other"]
# debts — кто кому должен (В6); balance, budget, savings — как /balance, /budget, фонды (В20)
Metric = Literal["sum", "list", "count", "debts", "balance", "budget", "savings"]
METRICS: list[str] = list(Metric.__args__)
MAX_CATEGORY_CANDIDATES = 6


class Query(BaseModel):
    model_config = ConfigDict(extra="ignore")

    metric: Metric
    type: Literal["EXPENSE", "INCOME"] | None = None
    category: str | None = None
    date_from: dt.date | None = None  # местные даты, включительно
    date_to: dt.date | None = None
    member: str | None = None  # только в семейном спейсе
    text: str | None = None  # поиск по note / raw_text


class MoneyPart(BaseModel):
    """Одна из сумм сверки баланса: «60 рублей + 200$ + 200 египетских фунтов»."""

    model_config = ConfigDict(extra="ignore")

    amount: Decimal
    currency: str | None = None  # ISO 4217; null = базовая валюта


MAX_BALANCE_PARTS = 10


class ParsedMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    intent: Intent
    amount: Decimal | None = None
    currency: str | None = None  # ISO 4217; null = не указана
    category: str | None = None
    from_category: str | None = None  # перенос между фондами: откуда (specs/v2 В21)
    note: str | None = None
    date: dt.date | None = None  # местная дата, если в тексте есть указание на день
    # накопления и долги (specs/v2 В5, В6): in — деньги пришли ко мне, out — ушли от меня
    direction: Literal["in", "out"] | None = None
    counterparty: str | None = None  # с кем долг
    # set_balance: все названные суммы, каждая со своей валютой (карты, наличные, валюты)
    balance_parts: list[MoneyPart] | None = None
    multiple_records: bool = False
    query: Query | None = None
    clarification: str | None = None
    # что именно не хватает для записи — по нему переспрос получает кнопки (specs/v2 В10)
    clarification_kind: ClarificationKind | None = None
    category_candidates: list[str] | None = None
    transcript: str | None = None  # только для голосовых (SPEC 14.1)


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def _enum_or_string(values: list[str]) -> dict[str, Any]:
    return {"type": "string", "enum": values} if values else {"type": "string"}


def response_schema(
    categories: list[str], members: list[str], transcript: bool = False
) -> dict[str, Any]:
    """JSON Schema ответа: категории и участники — enum, модель не может их выдумать."""
    category = _nullable(_enum_or_string(categories))
    query = {
        "type": "object",
        "properties": {
            "metric": {"type": "string", "enum": METRICS},
            "type": _nullable({"type": "string", "enum": ["EXPENSE", "INCOME"]}),
            "category": category,
            "date_from": _nullable({"type": "string", "format": "date"}),
            "date_to": _nullable({"type": "string", "format": "date"}),
            "member": _nullable(_enum_or_string(members)),
            "text": _nullable({"type": "string"}),
        },
        "required": ["metric", "type", "category", "date_from", "date_to", "member", "text"],
    }
    properties = {
        "intent": {
            "type": "string",
            "enum": [
                "expense",
                "income",
                "saving",
                "debt",
                "allocate",
                "question",
                "set_balance",
                "unclear",
            ],
        },
        "amount": _nullable({"type": "number"}),
        "currency": _nullable({"type": "string"}),
        "category": category,
        "from_category": category,
        "note": _nullable({"type": "string"}),
        "date": _nullable({"type": "string", "format": "date"}),
        "direction": _nullable({"type": "string", "enum": ["in", "out"]}),
        "counterparty": _nullable({"type": "string"}),
        "balance_parts": _nullable(
            {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "amount": {"type": "number"},
                        "currency": _nullable({"type": "string"}),
                    },
                    "required": ["amount", "currency"],
                },
                "maxItems": MAX_BALANCE_PARTS,
            }
        ),
        "multiple_records": {"type": "boolean"},
        "query": _nullable(query),
        "clarification": _nullable({"type": "string"}),
        "clarification_kind": _nullable(
            {"type": "string", "enum": ["amount", "type", "category", "other"]}
        ),
        "category_candidates": _nullable(
            {
                "type": "array",
                "items": _enum_or_string(categories),
                "maxItems": MAX_CATEGORY_CANDIDATES,
            }
        ),
    }
    if transcript:
        properties = {"transcript": {"type": "string"}, **properties}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "propertyOrdering": list(properties),
    }


MAX_SPLIT_RECORDS = 10


class SplitRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    intent: Literal["expense", "income", "allocate"]
    amount: Decimal | None = None
    currency: str | None = None
    category: str | None = None
    note: str | None = None
    date: dt.date | None = None

    def as_parsed(self) -> ParsedMessage:
        return ParsedMessage(**self.model_dump(), multiple_records=False)


class SplitMessage(BaseModel):
    """Ответ агента-делителя (SPEC 14.1): по элементу на запись."""

    model_config = ConfigDict(extra="ignore")

    records: list[SplitRecord]


def split_schema(categories: list[str], members: list[str]) -> dict[str, Any]:
    single = response_schema(categories, members)["properties"]
    item_fields = ("amount", "currency", "category", "note", "date")
    item = {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["expense", "income", "allocate"]},
            **{name: single[name] for name in item_fields},
        },
        "required": ["intent", *item_fields],
    }
    return {
        "type": "object",
        "properties": {"records": {"type": "array", "items": item, "maxItems": MAX_SPLIT_RECORDS}},
        "required": ["records"],
    }
