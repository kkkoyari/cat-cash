"""Эталонный набор SPEC 7.5 против реального Gemini. Запуск вручную: uv run pytest -m llm"""

import asyncio
import shutil
import subprocess
from datetime import date
from decimal import Decimal

import pytest

from catcash.config import Settings
from catcash.i18n.en import CATEGORY_NAMES as EN_NAMES
from catcash.i18n.ru import CATEGORY_NAMES as RU_NAMES
from catcash.llm import parser
from catcash.llm.client import Audio, GeminiClient
from catcash.services.spaces import DEFAULT_CATEGORIES, DEFAULT_INCOME_CATEGORIES

pytestmark = pytest.mark.llm

CTX = parser.ParseContext(
    today=date(2026, 10, 21),  # среда
    timezone="Europe/Moscow",
    base_currency="RUB",
    categories=[RU_NAMES[key] for key, _, _ in DEFAULT_CATEGORIES],
    default_category="Другое",
    income_categories=[RU_NAMES[key] for key, _, _ in DEFAULT_INCOME_CATEGORIES],
    default_income_category="Прочие доходы",
    members=["Герман"],
)

# Английский спейс (SPEC 16): категории по-английски, переспрос — по-английски.
CTX_EN = parser.ParseContext(
    today=date(2026, 10, 21),
    timezone="Europe/London",
    base_currency="USD",
    categories=[EN_NAMES[key] for key, _, _ in DEFAULT_CATEGORIES],
    default_category="Other",
    income_categories=[EN_NAMES[key] for key, _, _ in DEFAULT_INCOME_CATEGORIES],
    default_income_category="Other income",
    members=["Alex"],
    language="en",
)

# текст → (intent, amount, currency, category, date)
GOLDEN = [
    ("такси 1200", ("expense", 1200, None, "Транспорт", None)),
    ("такси 1200 вчера", ("expense", 1200, None, "Транспорт", date(2026, 10, 20))),
    ("продукты 3400 13 октября", ("expense", 3400, None, "Продукты", date(2026, 10, 13))),
    ("пятёрочка 2400 в пятницу", ("expense", 2400, None, "Продукты", date(2026, 10, 16))),
    ("50 лари хинкали", ("expense", 50, "GEL", "Кафе и рестораны", None)),
    ("20 долларов подписка", ("expense", 20, "USD", "Подписки", None)),
    ("+50000", ("income", 50000, None, "Прочие доходы", None)),
    ("+1000$ зарплата", ("income", 1000, "USD", "Зарплата", None)),
    ("вернули долг 2000", ("income", 2000, None, "Возвраты", None)),
    ("+2000 еда", ("allocate", 2000, None, "Продукты", None)),
    # валюты не из примеров промпта (журнал решений, этап 4)
    ("100 тугриков", ("expense", 100, "MNT", "Другое", None)),
    ("20 бел рублей подписка", ("expense", 20, "BYN", "Подписки", None)),
]


GOLDEN_EN = [
    ("taxi 12", ("expense", 12, None, "Transport", None)),
    ("groceries 34 yesterday", ("expense", 34, None, "Groceries", date(2026, 10, 20))),
    ("+5000 salary", ("income", 5000, None, "Salary", None)),
    ("такси 1200", ("expense", 1200, None, "Transport", None)),  # ввод на другом языке
]


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = Settings()  # type: ignore[call-arg]
    if not settings.gemini_api_key.get_secret_value():
        pytest.skip("GEMINI_API_KEY не задан")
    return settings


@pytest.fixture(autouse=True)
async def _throttle():
    """Бесплатный тариф Gemini ограничивает запросы в минуту — идём не быстрее ~12 в минуту."""
    yield
    await asyncio.sleep(5)


@pytest.fixture
def client(settings: Settings) -> GeminiClient:
    return GeminiClient(
        settings.gemini_api_key.get_secret_value(),
        timeout_seconds=max(settings.llm_timeout_seconds, 15),
        max_concurrency=1,
    )


async def _parse(client, settings, text, ctx=CTX):
    _, response = await parser.parse_message(client, settings.gemini_model, ctx, text)
    return response.value


@pytest.mark.parametrize(("text", "expected"), GOLDEN, ids=[g[0] for g in GOLDEN])
async def test_record(client, settings, text, expected):
    p = await _parse(client, settings, text)
    intent, amount, currency, category, day = expected
    assert p.intent == intent
    assert p.amount == Decimal(amount)
    assert (p.currency or None) == currency
    outcome = parser.postprocess(p, CTX)  # категория дохода по умолчанию — из пост-обработки
    assert outcome.parsed.category == category
    assert p.date == day


@pytest.mark.parametrize(("text", "expected"), GOLDEN_EN, ids=[g[0] for g in GOLDEN_EN])
async def test_record_english(client, settings, text, expected):
    p = await _parse(client, settings, text, CTX_EN)
    intent, amount, currency, category, day = expected
    assert (p.intent, p.amount, p.currency or None, p.date) == (intent, amount, currency, day)
    assert parser.postprocess(p, CTX_EN).parsed.category == category


async def test_english_clarification(client, settings):
    """Переспрос — на языке спейса, даже если вопрос задан по-русски."""
    p = await _parse(client, settings, "кофе", CTX_EN)
    assert p.intent == "unclear"
    assert p.clarification and not any("а" <= ch <= "я" for ch in p.clarification.lower())


async def test_question(client, settings):
    p = await _parse(client, settings, "сколько мы потратили на такси в сентябре?")
    assert p.intent == "question" and p.query is not None
    assert (p.query.metric, p.query.type) == ("sum", "EXPENSE")
    assert "такси" in (p.query.text or "").lower()
    assert (p.query.date_from, p.query.date_to) == (date(2026, 9, 1), date(2026, 9, 30))


async def test_unclear(client, settings):
    assert (await _parse(client, settings, "кофе")).intent == "unclear"


async def test_multiple(client, settings):
    assert (await _parse(client, settings, "хлеб 80, молоко 120")).multiple_records is True


async def test_splitter(client, settings):
    text = "хлеб 80, молоко 120 и +500 кешбэк"
    p = await _parse(client, settings, text)
    assert p.multiple_records is True
    outcome, _ = await parser.split_message(client, settings.gemini_model, CTX, text, p)
    got = [(part.parsed.intent, part.parsed.amount) for part in outcome.parts]
    assert got == [("expense", 80), ("expense", 120), ("income", 500)]
    assert outcome.parts[2].parsed.category == "Проценты и кэшбэк"


def _voice(tmp_path, phrase: str) -> bytes:
    """Настоящее голосовое: macOS say (Милена) → OGG/Opus, как у Telegram."""
    if not (shutil.which("say") and shutil.which("ffmpeg")):
        pytest.skip("нужны say и ffmpeg")
    aiff, ogg = tmp_path / "v.aiff", tmp_path / "v.ogg"
    subprocess.run(["say", "-v", "Milena", "-o", str(aiff), phrase], check=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(aiff), "-c:a", "libopus", str(ogg)],
        check=True,
    )
    return ogg.read_bytes()


async def test_voice(client, settings, tmp_path):
    audio = Audio(_voice(tmp_path, "такси тысяча двести рублей вчера"))
    outcome, response = await parser.parse_voice(client, settings.gemini_model, CTX, audio)
    p = response.value
    assert (p.intent, p.amount, p.date) == ("expense", 1200, date(2026, 10, 20))
    assert outcome.parsed.category == "Транспорт"
    assert "такси" in (p.transcript or "").lower()
