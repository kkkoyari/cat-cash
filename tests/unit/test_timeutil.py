from datetime import UTC, date, datetime

import pytest

from catcash.services import timeutil


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    ("day", "tz", "start_day", "expected"),
    [
        # Москва UTC+3: 1 окт 00:00 MSK = 30 сен 21:00 UTC
        (date(2026, 10, 21), "Europe/Moscow", 1, (utc(2026, 9, 30, 21), utc(2026, 10, 31, 21))),
        (date(2026, 10, 1), "Europe/Moscow", 1, (utc(2026, 9, 30, 21), utc(2026, 10, 31, 21))),
        # день начала 25: 21 окт ещё в периоде, начавшемся 25 сен
        (date(2026, 10, 21), "Europe/Moscow", 25, (utc(2026, 9, 24, 21), utc(2026, 10, 24, 21))),
        (date(2026, 10, 25), "Europe/Moscow", 25, (utc(2026, 10, 24, 21), utc(2026, 11, 24, 21))),
        # переход через год
        (date(2026, 12, 31), "Asia/Tbilisi", 1, (utc(2026, 11, 30, 20), utc(2026, 12, 31, 20))),
        (date(2027, 1, 10), "Europe/Moscow", 15, (utc(2026, 12, 14, 21), utc(2027, 1, 14, 21))),
        # летнее время: март в Берлине начинается в UTC+1, апрель — в UTC+2
        (date(2026, 3, 30), "Europe/Berlin", 1, (utc(2026, 2, 28, 23), utc(2026, 3, 31, 22))),
        # отрицательное смещение
        (date(2026, 10, 21), "America/New_York", 1, (utc(2026, 10, 1, 4), utc(2026, 11, 1, 4))),
    ],
)
def test_period_bounds(day, tz, start_day, expected):
    assert timeutil.period_bounds(day, tz, start_day) == expected


def test_period_bounds_are_contiguous():
    _, end = timeutil.period_bounds(date(2026, 10, 21), "Europe/Berlin", 1)
    next_start, _ = timeutil.period_bounds(date(2026, 11, 1), "Europe/Berlin", 1)
    assert end == next_start


def test_local_date_near_midnight():
    # 21:30 UTC 20 окт = 00:30 MSK 21 окт
    assert timeutil.local_date(utc(2026, 10, 20, 21, 30), "Europe/Moscow") == date(2026, 10, 21)
    assert timeutil.local_date(utc(2026, 10, 20, 20, 30), "Europe/Moscow") == date(2026, 10, 20)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("ru", "Europe/Moscow"),
        ("uk", "Europe/Kyiv"),
        ("ka", "Asia/Tbilisi"),
        ("en-US", "Europe/London"),
        ("de", "Europe/Moscow"),
        (None, "Europe/Moscow"),
    ],
)
def test_guess_timezone(code, expected):
    assert timeutil.guess_timezone(code, "Europe/Moscow") == expected


def test_utc_offset_label():
    assert timeutil.utc_offset_label("Europe/Moscow", utc(2026, 10, 21)) == "UTC+3"
    assert timeutil.utc_offset_label("Asia/Kolkata", utc(2026, 10, 21)) == "UTC+5:30"
    assert timeutil.utc_offset_label("America/New_York", utc(2026, 1, 1)) == "UTC−5"


def test_popular_timezones_are_valid():
    assert all(timeutil.is_valid_timezone(tz) for tz in timeutil.POPULAR_TIMEZONES)


def test_timezone_by_location():
    assert timeutil.timezone_by_location(41.7151, 44.8271) == "Asia/Tbilisi"
