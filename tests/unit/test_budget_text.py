from datetime import UTC, datetime
from decimal import Decimal

from catcash.bot import formatting
from catcash.db.models import BudgetAllocation, BudgetPeriod, Category
from catcash.i18n import ru as RU
from catcash.services import alerts, budgets

NBSP = " "
FOOD = Category(id=1, emoji="🛒", name="Продукты")
TAXI = Category(id=2, emoji="🚕", name="Транспорт")
CAFE = Category(id=3, emoji="🍽", name="Кафе и рестораны")
HOME = Category(id=4, emoji="🏠", name="Дом")
OCTOBER = BudgetPeriod(
    period_start=datetime(2026, 9, 30, 21, tzinfo=UTC),
    period_end=datetime(2026, 10, 31, 21, tzinfo=UTC),
)


def test_parse_template():
    text = (
        "🛒 продукты 40 000\nКафе и рестораны: 15000,50\nТранспорт — 10000\nКосмос 5\nпросто текст"
    )
    parsed = budgets.parse_template(text, [FOOD, TAXI, CAFE])
    assert parsed.amounts == {
        1: Decimal("40000.00"),
        3: Decimal("15000.50"),
        2: Decimal("10000.00"),
    }
    assert parsed.errors == ["Космос 5", "просто текст"]
    assert budgets.parse_template("Очистить", [FOOD]).clear


def test_parse_template_with_expressions():
    text = "Продукты 100+50+200\nТранспорт: 1 000 + 500 − 250\nКафе и рестораны 100-200"
    parsed = budgets.parse_template(text, [FOOD, TAXI, CAFE])
    assert parsed.amounts == {1: Decimal("350.00"), 2: Decimal("1250.00")}
    assert parsed.errors == ["Кафе и рестораны 100-200"]  # бюджет не может быть отрицательным


def test_alert_suggestion_matches_spec_example():
    assert alerts.suggestion(Decimal("42000"), Decimal("33600")) == Decimal("5000")
    assert alerts.suggestion(Decimal("10000"), Decimal("12300")) == Decimal("3000")
    assert alerts.suggestion(Decimal("500"), Decimal("450")) == Decimal("100")


def test_period_labels():
    assert formatting.period_range(OCTOBER, "Europe/Moscow", RU) == "1–31 окт"
    assert formatting.period_month(OCTOBER, "Europe/Moscow") == 10
    shifted = BudgetPeriod(
        period_start=datetime(2026, 9, 24, 21, tzinfo=UTC),
        period_end=datetime(2026, 10, 24, 21, tzinfo=UTC),
    )
    assert formatting.period_range(shifted, "Europe/Moscow", RU) == "25 сен – 24 окт"
    assert formatting.period_month(shifted, "Europe/Moscow") == 10


def test_allocation_card_matches_spec():
    allocation = BudgetAllocation(
        original_amount=Decimal("2000"), original_currency="RUB", base_amount=Decimal("2000")
    )
    card = formatting.allocation_card(
        allocation, RU, category=FOOD, author="Герман", base_currency="RUB", month=10,
        category_budget=Decimal("42000"), balance=Decimal("46000"),
    )  # fmt: skip
    assert card.splitlines() == [
        f"➕ 2{NBSP}000 RUB → 🛒 Продукты на октябрь — Герман",
        f"   Бюджет категории: 42{NBSP}000 RUB · Баланс: 46{NBSP}000 RUB",
    ]
    short = formatting.allocation_card(
        allocation, RU, category=FOOD, author="Герман", base_currency="RUB", month=10,
        category_budget=Decimal("42000"), balance=Decimal("46000"), shortfall=Decimal(6000),
    )  # fmt: skip
    assert short.splitlines()[-1] == f"⚠ Бюджет больше баланса на 6{NBSP}000 RUB"


def test_alert_texts_match_spec():
    common = dict(category=FOOD, budget=Decimal("42000"), suggestion=Decimal("5000"),
                  balance=Decimal("46000"), base_currency="RUB")  # fmt: skip
    text = formatting.alert(RU, threshold=80, spent=Decimal("33600"), pct=80, **common)
    assert text.splitlines() == [
        f"⚠ 🛒 Продукты: потрачено 33{NBSP}600 из 42{NBSP}000 RUB (80%).",
        f"Можно увеличить бюджет: «+5{NBSP}000 продукты». Баланс: 46{NBSP}000 RUB.",
    ]
    over = formatting.alert(RU, threshold=100, spent=Decimal("43000"), pct=102, **common)
    assert over.startswith("🔴 Лимит превышен: 🛒 Продукты: потрачено")


def _summary(lines, unbudgeted=(), spent_total=None):
    lines = [
        budgets.CategoryLine(c, Decimal(lim), Decimal(al), Decimal(sp)) for c, lim, al, sp in lines
    ]
    unb = [budgets.CategoryLine(c, Decimal(0), Decimal(0), Decimal(sp)) for c, sp in unbudgeted]
    total = spent_total if spent_total is not None else sum(x.spent for x in lines + unb)
    return budgets.PeriodSummary(OCTOBER, lines, unb, Decimal(total))


def test_budget_report():
    summary = _summary(
        [(FOOD, 40000, 2000, 31200), (TAXI, 10000, 0, 10600)], unbudgeted=[(HOME, 3000)]
    )
    report = formatting.budget_report(
        summary, RU, tz="Europe/Moscow", base_currency="RUB", balance=Decimal("46000")
    )
    assert report.splitlines() == [
        f"Бюджет октября (1–31 окт): 52{NBSP}000 RUB · Баланс: 46{NBSP}000 RUB",
        f"🛒 Продукты: 42{NBSP}000 · 80% · потрачено 31{NBSP}200 (74%)",
        f"🚕 Транспорт: 10{NBSP}000 · 19% · потрачено 10{NBSP}600 (106%) ⚠",
        f"Без лимита: 🏠 Дом 3{NBSP}000",
        f"Итого потрачено: 44{NBSP}800 из 52{NBSP}000 RUB",
        # по плану осталось только 10 800 в продуктах: перерасход такси план не уменьшает
        f"Осталось по плану: 10{NBSP}800 RUB — баланс покрывает ✅",
    ]
    short = formatting.budget_report(
        summary, RU, tz="Europe/Moscow", base_currency="RUB", balance=Decimal("4000")
    )
    assert short.splitlines()[-1] == f"⚠ Баланса не хватает на план: −6{NBSP}800 RUB"


def test_budget_report_without_template():
    summary = _summary([], unbudgeted=[(HOME, 3000)])
    report = formatting.budget_report(
        summary, RU, tz="Europe/Moscow", base_currency="RUB", balance=Decimal("-3000")
    )
    assert report.splitlines()[0] == "Бюджет октября (1–31 окт) не задан."
    assert report.splitlines()[-2] == f"Баланс: −3{NBSP}000 RUB"
    assert report.splitlines()[-1] == "Задать бюджет по категориям — /settings → Бюджет."


def test_month_summary_texts():
    november = BudgetPeriod(
        period_start=datetime(2026, 10, 31, 21, tzinfo=UTC),
        period_end=datetime(2026, 11, 30, 21, tzinfo=UTC),
    )
    closed = _summary([(FOOD, 102000, 0, 96300)])
    roll = budgets.RollResult(closed, november, Decimal("100000"), Decimal("51700"))
    assert formatting.month_summary(
        roll, RU, tz="Europe/Moscow", base_currency="RUB"
    ).splitlines() == [
        f"📊 Итог октября: потрачено 96{NBSP}300 из 102{NBSP}000 RUB.",
        f"Осталось 5{NBSP}700 RUB.",
        f"Баланс: 51{NBSP}700 RUB.",
        f"Бюджет ноября: 100{NBSP}000 RUB (по шаблону).",
    ]
    over = budgets.RollResult(_summary([(FOOD, 10000, 0, 13200)]), november, Decimal(0),
                              Decimal("-3200"))  # fmt: skip
    lines = formatting.month_summary(over, RU, tz="Europe/Moscow", base_currency="RUB").splitlines()
    assert lines[1:] == [
        f"Перерасход 3{NBSP}200 RUB.",
        f"Баланс: −3{NBSP}200 RUB.",
        "Бюджет ноября не задан — /settings → Бюджет.",
    ]


def test_forecast_factor():
    early = datetime(2026, 10, 2, 9, tzinfo=UTC)  # 2 октября по Москве — рано
    assert budgets.forecast_factor(OCTOBER, "Europe/Moscow", early) is None
    tenth = datetime(2026, 10, 10, 9, tzinfo=UTC)
    assert budgets.forecast_factor(OCTOBER, "Europe/Moscow", tenth) == Decimal(31) / 10
    after = datetime(2026, 11, 2, tzinfo=UTC)
    assert budgets.forecast_factor(OCTOBER, "Europe/Moscow", after) is None


def test_budget_report_with_forecast():
    summary = _summary([(FOOD, 40000, 0, 20000), (TAXI, 10000, 0, 2000)])
    report = formatting.budget_report(
        summary, RU, tz="Europe/Moscow", base_currency="RUB", balance=Decimal(0),
        forecast_factor=Decimal(31) / 10,
    )  # fmt: skip
    lines = report.splitlines()
    assert lines[1].endswith(f"потрачено 20{NBSP}000 (50%) 📈 ~62{NBSP}000")
    assert lines[2].endswith("(20%)")  # прогноз 6 200 < 10 000 — без пометки
    assert f"Прогноз на конец месяца: ~68{NBSP}200 RUB" in lines


def test_pace_alert_text():
    text = formatting.alert(
        RU,
        category=FOOD, threshold=0, budget=Decimal(42000), spent=Decimal(16000), pct=38,
        suggestion=Decimal(7000), balance=Decimal(46000), base_currency="RUB",
        forecast=Decimal("48123"),
    )  # fmt: skip
    assert text.splitlines()[0] == (
        f"📈 🛒 Продукты: при текущем темпе к концу месяца выйдет ~48{NBSP}100 из 42{NBSP}000 RUB."
    )
