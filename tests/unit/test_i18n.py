"""Словари ru и en (SPEC 16): одинаковый набор имён, сигнатуры и стартовые справочники."""

import inspect
from datetime import date
from decimal import Decimal

import pytest

from catcash import i18n
from catcash.bot import formatting
from catcash.i18n import en, ru
from catcash.services.spaces import DEFAULT_CATEGORIES, DEFAULT_INCOME_CATEGORIES


def _public(module) -> dict[str, object]:
    return {
        name: value
        for name, value in vars(module).items()
        if not name.startswith("_") and not inspect.ismodule(value) and value is not date
    }


def test_same_names_and_signatures():
    ru_names, en_names = _public(ru), _public(en)
    assert set(ru_names) == set(en_names)
    for name, value in ru_names.items():
        if callable(value):
            assert inspect.signature(value) == inspect.signature(en_names[name]), name
        else:
            assert type(value) is type(en_names[name]), name


def test_category_names_cover_starter_keys():
    keys = {key for key, _, _ in DEFAULT_CATEGORIES + DEFAULT_INCOME_CATEGORIES}
    for t in i18n.all_texts():
        assert set(t.CATEGORY_NAMES) == keys
        names = [name.lower() for name in t.CATEGORY_NAMES.values()]
        assert len(names) == len(set(names))  # уникальны без учёта регистра, как в БД


def test_menu_labels_do_not_overlap():
    labels = [
        getattr(t, name) for t in i18n.all_texts() for name in dir(t) if name.startswith("MENU_")
    ]
    labels = [x for x in labels if x not in (ru.MENU_PLACEHOLDER, en.MENU_PLACEHOLDER)]
    assert len(labels) == len(set(labels))


@pytest.mark.parametrize(
    ("code", "language"),
    [
        ("ru", "ru"), ("uk", "ru"), ("be", "ru"), ("kk", "ru"), ("ky", "ru"), ("uz", "ru"),
        ("hy", "ru"), ("ka", "ru"), ("ru-RU", "ru"), ("en", "en"), ("de", "en"), (None, "en"),
    ],
)  # fmt: skip
def test_detect(code, language):
    assert i18n.detect(code) == language


def test_english_numbers_and_dates():
    assert formatting.amount(Decimal("1200.50"), en) == "1,200.50"
    assert formatting.money(Decimal("-3200"), "USD", en) == "−3,200 USD"
    today = date(2026, 10, 21)
    assert formatting.day(date(2026, 10, 13), today, en) == "Oct 13"
    assert formatting.day(date(2026, 10, 20), today, en) == "yesterday"
    assert en.date_range(date(2026, 9, 25), date(2026, 10, 24)) == "Sep 25 – Oct 24"
    assert en.date_range(date(2026, 10, 1), date(2026, 10, 31)) == "Oct 1–31"
    assert [en.plural_records(n) for n in (1, 2)] == ["1 record", "2 records"]
