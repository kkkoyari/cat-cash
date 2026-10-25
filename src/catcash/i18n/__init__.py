"""Тексты бота на двух языках (SPEC 16): модули ru и en с одинаковым набором имён.

Пакет без aiogram — тексты нужны и боту, и сервисам, и пост-обработке LLM.
"""

from types import ModuleType

from catcash.i18n import en, ru

Texts = ModuleType
LANGUAGES = ("ru", "en")
DEFAULT_LANGUAGE = "ru"
_MODULES = {"ru": ru, "en": en}

# Автоопределение по language_code Telegram: эти — по-русски, остальные — по-английски.
# kk, ky, uz, hy, ka — в этих странах ботом чаще пользуются по-русски; English — в одну кнопку.
RUSSIAN_CODES = {"ru", "uk", "be", "kk", "ky", "uz", "hy", "ka"}


def get(language: str) -> Texts:
    return _MODULES.get(language, ru)


def detect(language_code: str | None) -> str:
    if language_code and language_code.split("-")[0].lower() in RUSSIAN_CODES:
        return "ru"
    return "en"


def other(language: str) -> str:
    return "en" if language == "ru" else "ru"


def all_texts() -> tuple[Texts, ...]:
    return tuple(_MODULES.values())
