"""parse_message / parse_correction и пост-обработка ответа модели (SPEC 7.4, 7.6)."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from catcash.llm import prompts
from catcash.llm.client import Audio, LLMClient, LLMResponse
from catcash.llm.schemas import (
    MAX_SPLIT_RECORDS,
    ParsedMessage,
    SplitMessage,
    response_schema,
    split_schema,
)

MAX_TEXT_LENGTH = 500
MAX_AMOUNT = Decimal("10000000")
MAX_AGE = timedelta(days=365)
CENT = Decimal("0.01")

OutcomeKind = Literal["record", "allocation", "question", "unclear", "multiple"]

NO_AMOUNT = "Не нашёл сумму — напишите, например, «такси 1200»"
TOO_BIG = "Сумма больше 10 000 000 — проверьте, пожалуйста, и пришлите ещё раз."
WHICH_CATEGORY = "В какую категорию добавить?"
TOO_OLD = "Можно записывать траты не старше года"
MULTIPLE = "Пришлите траты по одной в сообщении"
UNCLEAR = "Не понял — напишите, например, «такси 1200»."


@dataclass(frozen=True)
class ParseContext:
    today: date  # местная дата отправки сообщения
    timezone: str
    base_currency: str
    categories: list[str]  # активные категории спейса, по порядку
    default_category: str  # «Другое»
    income_categories: list[str] = field(default_factory=list)  # этап 6
    default_income_category: str | None = None  # «Прочие доходы»
    members: list[str] = field(default_factory=list)
    supported_currencies: frozenset[str] = frozenset()  # валюты последней загрузки курсов


@dataclass(frozen=True)
class Outcome:
    kind: OutcomeKind
    parsed: ParsedMessage
    reply: str | None = None  # текст переспроса для unclear / multiple
    parts: tuple["Outcome", ...] = ()  # kind == "multiple": записи от агента-делителя


def _unclear(parsed: ParsedMessage, reply: str) -> Outcome:
    return Outcome("unclear", parsed, reply)


def _match_category(name: str | None, categories: list[str]) -> str | None:
    if not name:
        return None
    lowered = name.strip().lower()
    return next((c for c in categories if c.lower() == lowered), None)


def _fmt_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def postprocess(parsed: ParsedMessage, ctx: ParseContext) -> Outcome:
    """Нормализация и правила SPEC 7.4 поверх ответа модели."""
    parsed = parsed.model_copy(
        update={
            "amount": parsed.amount.quantize(CENT, ROUND_HALF_UP)
            if parsed.amount is not None
            else None,
            "currency": parsed.currency.strip().upper() if parsed.currency else None,
            "category": _match_category(
                parsed.category,
                ctx.income_categories if parsed.intent == "income" else ctx.categories,
            ),
            "note": (parsed.note or "").strip() or None,
        }
    )

    if parsed.multiple_records:
        return Outcome("multiple", parsed, MULTIPLE)
    if parsed.intent == "unclear":
        return _unclear(parsed, (parsed.clarification or "").strip() or UNCLEAR)
    if parsed.intent == "question":
        return Outcome("question", parsed)

    if parsed.amount is None or parsed.amount <= 0:
        return _unclear(parsed, NO_AMOUNT)
    if parsed.amount > MAX_AMOUNT:
        return _unclear(parsed, TOO_BIG)

    if parsed.intent == "expense" and parsed.category is None:
        parsed = parsed.model_copy(update={"category": ctx.default_category})
    if parsed.intent == "income" and parsed.category is None:
        parsed = parsed.model_copy(update={"category": ctx.default_income_category})
    if parsed.intent == "allocate" and parsed.category is None:
        return _unclear(parsed, WHICH_CATEGORY)

    currency = parsed.currency
    if (
        currency is not None
        and currency != ctx.base_currency
        and currency not in ctx.supported_currencies
    ):
        return _unclear(parsed, f"Не знаю валюту {currency}")

    if parsed.intent == "allocate":
        return Outcome("allocation", parsed.model_copy(update={"date": None}))

    if parsed.date is not None:
        if parsed.date > ctx.today:
            return _unclear(
                parsed, f"Дата {_fmt_date(parsed.date)} ещё не наступила — когда была трата?"
            )
        if ctx.today - parsed.date > MAX_AGE:
            return _unclear(parsed, TOO_OLD)
    return Outcome("record", parsed)


def _validate(data: dict[str, Any]) -> ParsedMessage:
    return ParsedMessage.model_validate(data)


async def parse_message(
    client: LLMClient, model: str, ctx: ParseContext, text: str
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Разбор нового сообщения. LLMError — оба вызова не удались."""
    response = await client.generate_json(
        model=model,
        system=prompts.system_instruction(
            today=ctx.today,
            tz=ctx.timezone,
            base_currency=ctx.base_currency,
            categories=ctx.categories,
            members=ctx.members,
            income_categories=ctx.income_categories,
        ),
        user_text=text,
        schema=response_schema(ctx.categories + ctx.income_categories, ctx.members),
        validate=_validate,
    )
    return postprocess(response.value, ctx), response


async def parse_correction(
    client: LLMClient, model: str, ctx: ParseContext, record: dict[str, Any], text: str
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Правка reply-ем на карточку: модель возвращает запись целиком с новыми значениями."""
    response = await client.generate_json(
        model=model,
        system=prompts.correction_instruction(
            today=ctx.today,
            tz=ctx.timezone,
            base_currency=ctx.base_currency,
            categories=ctx.categories,
            members=ctx.members,
            income_categories=ctx.income_categories,
            record=record,
        ),
        user_text=text,
        schema=response_schema(ctx.categories + ctx.income_categories, ctx.members),
        validate=_validate,
    )
    return postprocess(response.value, ctx), response


def _validate_split(data: dict[str, Any]) -> SplitMessage:
    return SplitMessage.model_validate(data)


async def split_message(
    client: LLMClient, model: str, ctx: ParseContext, text: str, parsed: ParsedMessage
) -> tuple[Outcome, LLMResponse[SplitMessage]]:
    """Агент-делитель: несколько записей в одном сообщении (SPEC 14.1).

    Каждая запись проходит пост-обработку 7.4 отдельно; итог — Outcome("multiple", parts=...).
    """
    response = await client.generate_json(
        model=model,
        system=prompts.split_instruction(
            today=ctx.today,
            tz=ctx.timezone,
            base_currency=ctx.base_currency,
            categories=ctx.categories,
            members=ctx.members,
            income_categories=ctx.income_categories,
        ),
        user_text=text,
        schema=split_schema(ctx.categories + ctx.income_categories, ctx.members),
        validate=_validate_split,
    )
    parts = tuple(
        postprocess(record.as_parsed(), ctx)
        for record in response.value.records[:MAX_SPLIT_RECORDS]
    )
    return Outcome("multiple", parsed, MULTIPLE if not parts else None, parts), response


async def parse_voice(
    client: LLMClient, model: str, ctx: ParseContext, audio: Audio
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Голосовое: тот же разбор, аудио — во вложении, в ответе ещё и transcript."""
    system = prompts.system_instruction(
        today=ctx.today,
        tz=ctx.timezone,
        base_currency=ctx.base_currency,
        categories=ctx.categories,
        members=ctx.members,
        income_categories=ctx.income_categories,
    )
    response = await client.generate_json(
        model=model,
        system=prompts.VOICE_TASK + "\n\n" + system,
        user_text=prompts.VOICE_USER_TEXT,
        schema=response_schema(
            ctx.categories + ctx.income_categories, ctx.members, transcript=True
        ),
        validate=_validate,
        audio=audio,
    )
    return postprocess(response.value, ctx), response
