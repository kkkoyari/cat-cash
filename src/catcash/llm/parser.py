"""parse_message / parse_correction и пост-обработка ответа модели (SPEC 7.4, 7.6)."""

import dataclasses
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, NamedTuple

from catcash import i18n
from catcash.amounts import expand_sums
from catcash.llm import prompts
from catcash.llm.client import Audio, LLMClient, LLMResponse, Purpose
from catcash.llm.schemas import (
    MAX_SPLIT_RECORDS,
    MoneyPart,
    ParsedMessage,
    SplitMessage,
    response_schema,
    split_schema,
)

MAX_TEXT_LENGTH = 500
MAX_AMOUNT = Decimal("10000000")
MAX_BALANCE = Decimal("100000000000")  # сверка баланса (specs/v2 В19): numeric(14,2)
MAX_AGE = timedelta(days=365)
CENT = Decimal("0.01")

OutcomeKind = Literal["record", "allocation", "question", "set_balance", "unclear", "multiple"]


class Hint(NamedTuple):
    """Подсказка памяти спейса (specs/v2 В8): заметка → intent и категория."""

    key: str
    intent: str
    category: str | None


MAX_PROMPT_HINTS = 30
MAX_HINT_KEY = 40
_SPACES = re.compile(r"\s+")
_PUNCT = re.compile(r"[«»\"'.,!?;:()]")


def hint_key(note: str | None) -> str | None:
    """Ключ памяти по заметке: «Кофе », «КОФЕ!» → «кофе»; пусто или длинно — None."""
    if not note:
        return None
    key = _SPACES.sub(" ", _PUNCT.sub("", note)).strip().lower()
    return key if 0 < len(key) <= MAX_HINT_KEY else None


HINT_INTENTS = {"EXPENSE": "expense", "INCOME": "income", "SAVING": "saving", "DEBT": "debt"}


class Turn(NamedTuple):
    """Сообщение пользователя и переспрос бота на него (SPEC 8.3)."""

    text: str
    clarification: str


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
    savings_categories: list[str] = field(default_factory=list)  # фонды (В5)
    default_savings_category: str | None = None
    counterparties: list[str] = field(default_factory=list)  # известные должники (В6)
    supported_currencies: frozenset[str] = frozenset()  # валюты последней загрузки курсов
    language: str = "ru"  # язык спейса: ответы и переспросы (SPEC 16)
    dialog: tuple[Turn, ...] = ()  # сообщение — ответ на переспрос: прежние шаги, от первого
    hints: tuple[Hint, ...] = ()  # память спейса (В8)
    currency_aliases: dict[str, str] = field(default_factory=dict)  # «RUB здесь — BYN»
    text: str | None = None  # текст сообщения — для алиасов валют в пост-обработке
    hidden_categories: list[str] = field(default_factory=list)  # каталог (В9), не отклонённые

    def prompt_args(self) -> dict[str, Any]:
        return {
            "today": self.today,
            "tz": self.timezone,
            "base_currency": self.base_currency,
            "categories": self.categories,
            "members": self.members,
            "income_categories": self.income_categories,
            "default_category": self.default_category,
            "language": self.language,
            "savings_categories": self.savings_categories,
            "counterparties": self.counterparties,
            "hidden_categories": self.hidden_categories,
        }

    def hints_for(self, text: str | None) -> list[Hint]:
        """Подсказки, чья заметка есть в тексте (голосовое — свежие), не больше 30."""
        if text is None:
            return list(self.hints[:MAX_PROMPT_HINTS])
        lowered = text.lower()
        return [h for h in self.hints if h.key in lowered][:MAX_PROMPT_HINTS]

    @property
    def all_categories(self) -> list[str]:
        """Все категории для enum схемы: расходы, доходы, фонды, скрытые из каталога."""
        return (
            self.categories
            + self.income_categories
            + self.savings_categories
            + self.hidden_categories
        )


@dataclass(frozen=True)
class Outcome:
    kind: OutcomeKind
    parsed: ParsedMessage
    reply: str | None = None  # текст переспроса для unclear / multiple
    parts: tuple["Outcome", ...] = ()  # kind == "multiple": записи от агента-делителя
    suggest: str | None = None  # модель выбрала скрытую категорию каталога — предложить (В9)


def _unclear(parsed: ParsedMessage, reply: str) -> Outcome:
    return Outcome("unclear", parsed, reply)


def _match_category(name: str | None, categories: list[str]) -> str | None:
    if not name:
        return None
    lowered = name.strip().lower()
    return next((c for c in categories if c.lower() == lowered), None)


def _hidden_category(parsed: ParsedMessage, ctx: ParseContext) -> tuple[ParsedMessage, str | None]:
    """Модель выбрала скрытую категорию каталога (В9): запись — в лучшую активную (первая
    активная из category_candidates, иначе по умолчанию), скрытую — предложить включить."""
    if parsed.intent != "expense":
        return parsed, None
    hidden = _match_category(parsed.category, ctx.hidden_categories)
    if hidden is None:
        return parsed, None
    active = next(
        (
            c
            for name in parsed.category_candidates or ()
            if (c := _match_category(name, ctx.categories))
        ),
        None,
    )
    return parsed.model_copy(update={"category": active, "category_candidates": None}), hidden


def _apply_memory(parsed: ParsedMessage, ctx: ParseContext) -> ParsedMessage:
    """Память спейса (В8): заметку здесь уже поправляли — тип и категория как тогда;
    модель вернула валюту, которую здесь поправляли, а в тексте нет её кода — алиас."""
    update: dict[str, Any] = {}
    key = hint_key(parsed.note)
    hint = next((h for h in ctx.hints if h.key == key), None) if key else None
    if hint is not None and parsed.intent in ("expense", "income", "saving"):
        if hint.intent in ("expense", "income", "saving"):
            category = _match_category(hint.category, _categories_of(hint.intent, ctx))
            if category is not None:
                update.update(intent=hint.intent, category=category)
    code = parsed.currency
    if code in ctx.currency_aliases and (ctx.text is None or code.lower() not in ctx.text.lower()):
        update["currency"] = ctx.currency_aliases[code]
    return parsed.model_copy(update=update) if update else parsed


def _categories_of(intent: str, ctx: ParseContext) -> list[str]:
    if intent == "income":
        return ctx.income_categories
    if intent == "saving":
        return ctx.savings_categories
    if intent == "debt":
        return []
    return ctx.categories


def postprocess(parsed: ParsedMessage, ctx: ParseContext) -> Outcome:
    """Нормализация и правила SPEC 7.4 поверх ответа модели."""
    t = i18n.get(ctx.language)
    parsed, suggest = _hidden_category(parsed, ctx)
    parsed = parsed.model_copy(
        update={
            "amount": parsed.amount.quantize(CENT, ROUND_HALF_UP)
            if parsed.amount is not None
            else None,
            "currency": parsed.currency.strip().upper() if parsed.currency else None,
            "category": _match_category(parsed.category, _categories_of(parsed.intent, ctx)),
            "from_category": _match_category(parsed.from_category, ctx.savings_categories)
            if parsed.intent == "saving"
            else None,
            "note": (parsed.note or "").strip() or None,
            "counterparty": (parsed.counterparty or "").strip() or None,
        }
    )

    remembered = _apply_memory(parsed, ctx)
    if remembered.category != parsed.category:
        suggest = None  # здесь эту заметку уже относили к своей категории
    parsed = remembered
    if parsed.intent == "set_balance":
        # несколько сумм в разных валютах — одна сверка, а не несколько записей
        return _set_balance(parsed, ctx, t)
    if parsed.multiple_records:
        return Outcome("multiple", parsed, t.MULTIPLE)
    if parsed.intent == "unclear":
        return _unclear(parsed, (parsed.clarification or "").strip() or t.UNCLEAR)
    if parsed.intent == "question":
        return Outcome("question", parsed)

    if parsed.amount is None or parsed.amount <= 0:
        # понятно, на что, но нет суммы — спросить только «Сколько?» (specs/v2 В10)
        if (parsed.note or parsed.counterparty) and parsed.intent in (
            "expense", "income", "saving", "debt",
        ):  # fmt: skip
            asked = parsed.model_copy(update={"clarification_kind": "amount"})
            return _unclear(asked, t.HOW_MUCH)
        return _unclear(parsed, t.NO_AMOUNT)
    if parsed.amount > MAX_AMOUNT:
        return _unclear(parsed, t.TOO_BIG)

    if parsed.intent == "expense" and parsed.category is None:
        parsed = parsed.model_copy(update={"category": ctx.default_category})
    if parsed.intent == "income" and parsed.category is None:
        parsed = parsed.model_copy(update={"category": ctx.default_income_category})
    if parsed.intent == "allocate" and parsed.category is None:
        return _unclear(parsed, t.WHICH_CATEGORY)
    if parsed.intent == "saving":
        parsed = _saving(parsed, ctx)
    if parsed.intent == "debt":
        if parsed.counterparty is None:
            return _unclear(parsed, t.DEBT_WHO)
        if parsed.direction is None:
            return _unclear(parsed.model_copy(update={"clarification_kind": "other"}),
                            t.DEBT_DIRECTION)  # fmt: skip
        parsed = parsed.model_copy(update={"category": None})
    if parsed.intent not in ("saving", "debt"):
        parsed = parsed.model_copy(update={"direction": None, "counterparty": None})

    currency = parsed.currency
    if (
        currency is not None
        and currency != ctx.base_currency
        and currency not in ctx.supported_currencies
    ):
        return _unclear(parsed, t.unknown_currency(currency))

    if parsed.intent == "allocate":
        return Outcome("allocation", parsed.model_copy(update={"date": None}))

    if parsed.date is not None:
        if parsed.date > ctx.today:
            return _unclear(parsed, t.future_date(parsed.date))
        if ctx.today - parsed.date > MAX_AGE:
            return _unclear(parsed, t.TOO_OLD)
    return Outcome("record", parsed, suggest=suggest if parsed.intent == "expense" else None)


def _saving(parsed: ParsedMessage, ctx: ParseContext) -> ParsedMessage:
    """Фонд по умолчанию и направление; from_category — перенос между фондами (specs/v2 В21).

    Назван только фонд-источник — это снятие из него; источник совпал с получателем — не перенос.
    """
    source, target = parsed.from_category, parsed.category
    if source is not None and target is None:
        return parsed.model_copy(update={"category": source, "from_category": None,
                                         "direction": "in"})  # fmt: skip
    if source is not None and source != target:
        return parsed.model_copy(update={"direction": "out"})
    return parsed.model_copy(
        update={
            "category": target or ctx.default_savings_category,
            "from_category": None,
            "direction": parsed.direction or "out",
        }
    )


def _set_balance(parsed: ParsedMessage, ctx: ParseContext, t: Any) -> Outcome:
    """«баланс 152000», «у меня 152к» — сколько денег на самом деле (specs/v2 В19); 0 — можно.

    Несколько сумм («60 рублей + 200$ + 200 EGP») — balance_parts; одна — amount и currency.
    После обработки суммы всегда в balance_parts, по одной на валюту названия.
    """
    parts = parsed.balance_parts or (
        [MoneyPart(amount=parsed.amount, currency=parsed.currency)]
        if parsed.amount is not None
        else []
    )
    parts = [
        MoneyPart(
            amount=p.amount.quantize(CENT, ROUND_HALF_UP),
            currency=(p.currency or "").strip().upper() or None,
        )
        for p in parts
    ]
    fixed = parsed.model_copy(update={"balance_parts": parts or None, "multiple_records": False})
    if not parts or any(p.amount < 0 for p in parts):
        return _unclear(fixed.model_copy(update={"clarification_kind": "amount"}), t.HOW_MUCH)
    if sum(p.amount for p in parts) > MAX_BALANCE:
        return _unclear(fixed, t.TOO_BIG)
    for part in parts:
        code = part.currency
        if code and code != ctx.base_currency and code not in ctx.supported_currencies:
            return _unclear(fixed, t.unknown_currency(code))
    return Outcome("set_balance", fixed)


def _validate(data: dict[str, Any]) -> ParsedMessage:
    return ParsedMessage.model_validate(data)


async def parse_message(
    client: LLMClient, ctx: ParseContext, text: str, purpose: Purpose = "parse"
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Разбор нового сообщения. LLMError — все звенья роутера не справились.

    purpose="questions" — повтор вопроса с невалидным query цепочкой для вопросов (SPEC 8.3).
    """
    response = await client.generate_json(
        purpose=purpose,
        system=prompts.system_instruction(**ctx.prompt_args())
        + prompts.memory_instruction(ctx.hints_for(text), ctx.currency_aliases)
        + prompts.dialog_instruction(ctx.dialog),
        user_text=expand_sums(text),  # «такси 100+50» → «такси 150» (SPEC 7.4)
        schema=response_schema(ctx.all_categories, ctx.members),
        validate=_validate,
    )
    return postprocess(response.value, dataclasses.replace(ctx, text=text)), response


async def parse_correction(
    client: LLMClient, ctx: ParseContext, record: dict[str, Any], text: str
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Правка reply-ем на карточку: модель возвращает запись целиком с новыми значениями.
    Скрытых категорий каталога здесь нет: их включают кнопкой или новой категорией (В9)."""
    ctx = dataclasses.replace(ctx, hidden_categories=[])
    response = await client.generate_json(
        purpose="correction",
        system=prompts.correction_instruction(**ctx.prompt_args(), record=record),
        user_text=expand_sums(text),  # «такси 100+50» → «такси 150» (SPEC 7.4)
        schema=response_schema(ctx.all_categories, ctx.members),
        validate=_validate,
    )
    # правка — явное указание человека: память спейса её не переписывает
    return postprocess(response.value, dataclasses.replace(ctx, hints=(), text=text)), response


async def parse_voice_correction(
    client: LLMClient, ctx: ParseContext, record: dict[str, Any], audio: Audio
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Правка голосовым ответом на карточку: расшифровка и правка одним запросом."""
    ctx = dataclasses.replace(ctx, hidden_categories=[])
    response = await client.generate_json(
        purpose="correction",
        system=prompts.VOICE_TASK
        + "\n\n"
        + prompts.correction_instruction(**ctx.prompt_args(), record=record),
        user_text=prompts.VOICE_USER_TEXT,
        schema=response_schema(ctx.all_categories, ctx.members, transcript=True),
        validate=_validate,
        audio=audio,
    )
    return postprocess(response.value, dataclasses.replace(ctx, hints=())), response


def _validate_split(data: dict[str, Any]) -> SplitMessage:
    return SplitMessage.model_validate(data)


async def split_message(
    client: LLMClient, ctx: ParseContext, text: str, parsed: ParsedMessage
) -> tuple[Outcome, LLMResponse[SplitMessage]]:
    """Агент-делитель: несколько записей в одном сообщении (SPEC 14.1).

    Каждая запись проходит пост-обработку 7.4 отдельно; итог — Outcome("multiple", parts=...).
    Скрытых категорий каталога здесь нет: предложение — только под одной записью (В9).
    """
    ctx = dataclasses.replace(ctx, hidden_categories=[])
    response = await client.generate_json(
        purpose="split",
        system=prompts.split_instruction(**ctx.prompt_args())
        + prompts.dialog_instruction(ctx.dialog),
        user_text=expand_sums(text),  # «такси 100+50» → «такси 150» (SPEC 7.4)
        schema=split_schema(ctx.all_categories, ctx.members),
        validate=_validate_split,
    )
    parts = tuple(
        postprocess(record.as_parsed(), ctx)
        for record in response.value.records[:MAX_SPLIT_RECORDS]
    )
    reply = i18n.get(ctx.language).MULTIPLE if not parts else None
    return Outcome("multiple", parsed, reply, parts), response


async def parse_voice(
    client: LLMClient, ctx: ParseContext, audio: Audio
) -> tuple[Outcome, LLMResponse[ParsedMessage]]:
    """Голосовое: тот же разбор, аудио — во вложении, в ответе ещё и transcript."""
    system = (
        prompts.system_instruction(**ctx.prompt_args())
        + prompts.memory_instruction(ctx.hints_for(None), ctx.currency_aliases)
        + prompts.dialog_instruction(ctx.dialog)
    )
    response = await client.generate_json(
        purpose="parse",
        system=prompts.VOICE_TASK + "\n\n" + system,
        user_text=prompts.VOICE_USER_TEXT,
        schema=response_schema(ctx.all_categories, ctx.members, transcript=True),
        validate=_validate,
        audio=audio,
    )
    return postprocess(response.value, ctx), response
