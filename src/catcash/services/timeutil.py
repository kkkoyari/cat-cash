"""Часовые пояса и границы бюджетных периодов. В БД — только UTC."""

from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

# SPEC 8.2: угадывание пояса по language_code
LANGUAGE_TIMEZONES = {
    "ru": "Europe/Moscow",
    "uk": "Europe/Kyiv",
    "ka": "Asia/Tbilisi",
    "hy": "Asia/Yerevan",
    "kk": "Asia/Almaty",
    "be": "Europe/Minsk",
    "en": "Europe/London",
}

POPULAR_TIMEZONES = (
    "Europe/Kaliningrad",
    "Europe/Moscow",
    "Europe/Samara",
    "Asia/Yekaterinburg",
    "Asia/Novosibirsk",
    "Asia/Vladivostok",
    "Europe/Minsk",
    "Europe/Kyiv",
    "Asia/Tbilisi",
    "Asia/Yerevan",
    "Asia/Almaty",
    "Europe/Berlin",
)


def guess_timezone(language_code: str | None, default: str) -> str:
    if not language_code:
        return default
    return LANGUAGE_TIMEZONES.get(language_code.split("-")[0].lower(), default)


@lru_cache(maxsize=1)
def _valid_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_valid_timezone(name: str) -> bool:
    return name in _valid_timezones()


@lru_cache(maxsize=1)
def _finder():  # type: ignore[no-untyped-def]
    from timezonefinder import TimezoneFinder

    return TimezoneFinder()


def timezone_by_location(latitude: float, longitude: float) -> str | None:
    name = _finder().timezone_at(lng=longitude, lat=latitude)
    return name if name and is_valid_timezone(name) else None


def local_date(moment: datetime, tz: str) -> date:
    return moment.astimezone(ZoneInfo(tz)).date()


def utc_offset_label(tz: str, moment: datetime | None = None) -> str:
    """'UTC+3', 'UTC+5:30', 'UTC−1'."""
    offset = (moment or datetime.now(UTC)).astimezone(ZoneInfo(tz)).utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "−"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours}" + (f":{rest:02d}" if rest else "")


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def period_bounds(local_day: date, tz: str, month_start_day: int) -> tuple[datetime, datetime]:
    """Бюджетный месяц, содержащий местную дату local_day: [start_utc, end_utc).

    Период начинается в 00:00 местного времени дня month_start_day (SPEC 6.2).
    """
    zone = ZoneInfo(tz)
    year, month = local_day.year, local_day.month
    if local_day.day < month_start_day:
        year, month = _shift_month(year, month, -1)
    next_year, next_month = _shift_month(year, month, 1)
    start = datetime(year, month, month_start_day, tzinfo=zone)
    end = datetime(next_year, next_month, month_start_day, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def local_noon_utc(local_day: date, tz: str) -> datetime:
    """Местный полдень даты — время траты, если в сообщении указан только день (SPEC 8.4)."""
    return datetime(
        local_day.year, local_day.month, local_day.day, 12, tzinfo=ZoneInfo(tz)
    ).astimezone(UTC)
