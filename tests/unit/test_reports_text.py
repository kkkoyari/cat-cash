from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from catcash.bot import formatting
from catcash.db.models import Category, Space, Transaction, User
from catcash.i18n import ru as RU
from catcash.services import reports, spaces

NBSP = " "
TODAY = date(2026, 10, 21)
SPACE = Space(timezone="Europe/Moscow", month_start_day=1, type="personal")


@pytest.mark.parametrize(
    ("arg", "first", "last"),
    [
        ("", date(2026, 10, 1), date(2026, 10, 31)),
        ("неделя", date(2026, 10, 15), date(2026, 10, 21)),
        ("прошлый месяц", date(2026, 9, 1), date(2026, 9, 30)),
        ("сентябрь", date(2026, 9, 1), date(2026, 9, 30)),
        ("Декабрь", date(2025, 12, 1), date(2025, 12, 31)),
        ("май", date(2026, 5, 1), date(2026, 5, 31)),
        ("2026-02", date(2026, 2, 1), date(2026, 2, 28)),
    ],
)
def test_parse_period(arg, first, last):
    period = reports.parse_period(arg, SPACE, TODAY)
    assert (period.first_day, period.last_day) == (first, last)
    midnight = datetime(first.year, first.month, first.day, tzinfo=ZoneInfo("Europe/Moscow"))
    assert period.start == midnight.astimezone(UTC)


@pytest.mark.parametrize("arg", ["вчера", "2026-13", "абракадабра"])
def test_parse_period_unknown(arg):
    assert reports.parse_period(arg, SPACE, TODAY) is None


def test_period_with_month_start_day():
    space = Space(timezone="Europe/Moscow", month_start_day=25, type="personal")
    period = reports.parse_period("октябрь", space, TODAY)
    assert (period.first_day, period.last_day, period.month) == (
        date(2026, 9, 25), date(2026, 10, 24), 10,
    )  # fmt: skip


def test_plural_records():
    assert [RU.plural_records(n) for n in (1, 2, 5, 11, 21, 22, 112)] == [
        "1 запись", "2 записи", "5 записей", "11 записей", "21 запись", "22 записи", "112 записей",
    ]  # fmt: skip


def test_period_labels():
    september = reports.days_period(date(2026, 9, 1), date(2026, 9, 30), "Europe/Moscow")
    assert formatting.period_label(september, TODAY, RU) == "за сентябрь"
    week = reports.days_period(date(2026, 10, 13), date(2026, 10, 19), "Europe/Moscow")
    assert formatting.period_label(week, TODAY, RU) == "с 13 окт по 19 окт"
    one = reports.days_period(TODAY, TODAY, "Europe/Moscow")
    assert formatting.period_label(one, TODAY, RU) == "за сегодня"
    old = reports.budget_month(SPACE, date(2025, 3, 10))
    assert formatting.period_label(old, TODAY, RU) == "за март 2025"


def _answer(**kw) -> reports.QueryAnswer:
    period = reports.days_period(date(2026, 9, 1), date(2026, 9, 30), "Europe/Moscow")
    base = dict(metric="sum", type="EXPENSE", period=period, category=None, member=None, text=None)
    return reports.QueryAnswer(**(base | kw))


def test_query_answer_matches_spec_example():
    taxi = Category(id=2, emoji="🚕", name="Транспорт")
    answer = _answer(category=taxi, text="такси", total=Decimal(8400), count=7)
    text = formatting.query_answer(
        answer, RU, base_currency="RUB", today=TODAY, tz="Europe/Moscow", authors={}, categories={}
    )
    assert text == f"🚕 Транспорт («такси») за сентябрь: <b>8{NBSP}400 RUB</b>, 7 записей."
    nothing = formatting.query_answer(
        _answer(),
        RU,
        base_currency="RUB",
        today=TODAY,
        tz="Europe/Moscow",
        authors={},
        categories={},
    )
    assert nothing == "За этот период ничего не нашёл"


def test_query_answer_list_and_count():
    taxi = Category(id=2, emoji="🚕", name="Транспорт")
    rows = [
        Transaction(category_id=2, user_id=1, original_amount=Decimal(1200),
                    original_currency="RUB", note="такси",
                    spent_at=datetime(2026, 9, 20, 9, tzinfo=UTC)),
    ]  # fmt: skip
    answer = _answer(metric="list", total=Decimal(2400), count=2, rows=rows,
                     member=User(first_name="Вика"))  # fmt: skip
    text = formatting.query_answer(
        answer, RU, base_currency="RUB", today=TODAY, tz="Europe/Moscow",
        authors={1: "Вика"}, categories={2: taxi},
    )  # fmt: skip
    assert text.splitlines() == [
        f"Расходы, Вика, за сентябрь: <b>2{NBSP}400 RUB</b>, 2 записи.",
        "",
        f"• 20 сен · 🚕 Транспорт · <b>1{NBSP}200 RUB</b> · «такси» — Вика",
        "…и ещё 1",
    ]
    count = formatting.query_answer(
        _answer(metric="count", count=3, type="INCOME"), RU, base_currency="RUB", today=TODAY,
        tz="Europe/Moscow", authors={}, categories={},
    )  # fmt: skip
    assert count == "💰 Доходы за сентябрь: <b>3 записи</b>."


def test_report_text():
    period = reports.days_period(date(2026, 9, 1), date(2026, 9, 30), "Europe/Moscow")
    rep = reports.Report(
        period,
        income=Decimal(50000),
        expense=Decimal(46600),
        by_category=[(Category(emoji="🛒", name="Продукты"), Decimal(34600)),
                     (Category(emoji="🚕", name="Транспорт"), Decimal(12000))],
        income_by_category=[(Category(emoji="💼", name="Зарплата"), Decimal(50000))],
        by_member=[(User(first_name="Герман"), Decimal(30000)),
                   (User(first_name="Вика"), Decimal(16600))],
    )  # fmt: skip
    assert formatting.report(rep, RU, base_currency="RUB", today=TODAY).splitlines() == [
        "<b>📊 Отчёт за сентябрь</b> · 1–30 сен",
        "",
        f"<b>Доходы: 50{NBSP}000 RUB</b>",
        f"💼 Зарплата — 50{NBSP}000 (100%)",
        "",
        f"<b>Расходы: 46{NBSP}600 RUB</b>",
        f"🛒 Продукты — 34{NBSP}600 (74%)",
        f"🚕 Транспорт — 12{NBSP}000 (25%)",
        "",
        "<b>Кто сколько потратил</b>",
        f"👤 Герман — 30{NBSP}000",
        f"👤 Вика — 16{NBSP}600",
        "",
        f"Итог: <b>+3{NBSP}400 RUB</b> ✅",
    ]


def test_settings_parsers():
    assert spaces.parse_thresholds("80, 100%") == [80, 100]
    assert spaces.parse_thresholds("нет") == []
    for bad in ("80, сто", "0, 250", ""):
        with pytest.raises(spaces.SettingsInputError):
            spaces.parse_thresholds(bad)
    assert spaces.split_category_name("🐱  Кот ") == ("🐱", "Кот")
    assert spaces.split_category_name("Кафе и бары") == ("", "Кафе и бары")
    with pytest.raises(spaces.SettingsInputError):
        spaces.split_category_name("🐱")


def test_report_comparison():
    period = reports.budget_month(SPACE, TODAY)
    prev_period = reports.budget_month(SPACE, date(2026, 9, 10))
    food = Category(id=1, emoji="🛒", name="Продукты")
    previous = reports.Report(
        prev_period, Decimal(60000), Decimal(40000), [(food, Decimal(40000))], [], []
    )
    rep = reports.Report(
        period, Decimal(57000), Decimal(46000), [(food, Decimal(46000))], [], [], previous
    )
    lines = formatting.report(rep, RU, base_currency="RUB", today=TODAY).splitlines()
    assert f"🛒 Продукты — 46{NBSP}000 (100%, +15%)" in lines
    assert lines[-1] == (f"К прошлому месяцу: расходы +15% (40{NBSP}000 → 46{NBSP}000), доходы −5%")


def test_previous_period():
    month = reports.budget_month(SPACE, TODAY)
    prev = reports.previous_period(SPACE, month)
    assert (prev.first_day, prev.last_day) == (date(2026, 9, 1), date(2026, 9, 30))
    week = reports.days_period(date(2026, 10, 15), date(2026, 10, 21), "Europe/Moscow")
    prev = reports.previous_period(SPACE, week)
    assert (prev.first_day, prev.last_day) == (date(2026, 10, 8), date(2026, 10, 14))
