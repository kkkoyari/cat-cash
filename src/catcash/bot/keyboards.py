from aiogram.types import (
    ForceReply,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from catcash.bot import texts
from catcash.bot.callback_data import (
    AllocationCb,
    FamilyCb,
    OnboardingCb,
    SettingsCb,
    TopicCb,
    TxCb,
)
from catcash.db.models import Category, Space
from catcash.services import timeutil

ONBOARDING_CURRENCIES = ("RUB", "USD", "EUR", "GEL")


def onboarding_currency() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in ONBOARDING_CURRENCIES:
        builder.button(text=code, callback_data=OnboardingCb(action="cur", value=code))
    builder.button(text=texts.CURRENCY_OTHER, callback_data=OnboardingCb(action="cur_other"))
    builder.adjust(4, 1)
    return builder.as_markup()


def onboarding_timezone(guessed: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=texts.TZ_YES, callback_data=OnboardingCb(action="tz", value=guessed))
    builder.button(text=texts.TZ_LIST, callback_data=OnboardingCb(action="tz_list"))
    builder.adjust(2)
    return builder.as_markup()


def timezone_list() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for tz in timeutil.POPULAR_TIMEZONES:
        label = f"{tz.split('/')[-1].replace('_', ' ')} ({timeutil.utc_offset_label(tz)})"
        builder.button(text=label, callback_data=OnboardingCb(action="tz", value=tz))
    builder.adjust(2)
    return builder.as_markup()


def request_location() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=texts.SEND_LOCATION, request_location=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def force_reply(placeholder: str | None = None) -> ForceReply:
    return ForceReply(force_reply=True, input_field_placeholder=placeholder)


def transaction_card(tx_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=texts.BTN_EDIT, callback_data=TxCb(action="edit", id=tx_id))
    builder.button(text=texts.BTN_DELETE, callback_data=TxCb(action="del", id=tx_id))
    builder.adjust(2)
    return builder.as_markup()


def transaction_categories(tx_id: int, categories: list[Category]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category in categories:
        builder.button(
            text=f"{category.emoji} {category.name}".strip(),
            callback_data=TxCb(action="cat", id=tx_id, category_id=category.id),
        )
    builder.button(text=texts.BTN_CANCEL, callback_data=TxCb(action="cancel", id=tx_id))
    builder.adjust(2)
    return builder.as_markup()


def settings_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for text, action in (
        (texts.BTN_CURRENCY, "cur"),
        (texts.BTN_TIMEZONE, "tz"),
        (texts.BTN_MONTH_DAY, "msd"),
        (texts.BTN_BUDGET, "budget"),
        (texts.BTN_CATEGORIES, "cats"),
        (texts.BTN_ALERTS, "alerts"),
        (texts.BTN_WEEKLY, "weekly"),
        (texts.BTN_CLOSE, "close"),
    ):
        builder.button(text=text, callback_data=SettingsCb(action=action))
    builder.adjust(2)
    return builder.as_markup()


def _back(builder: InlineKeyboardBuilder, action: str = "menu") -> None:
    builder.button(text=texts.BTN_BACK, callback_data=SettingsCb(action=action))


def settings_timezones() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for tz in timeutil.POPULAR_TIMEZONES:
        label = f"{tz.split('/')[-1].replace('_', ' ')} ({timeutil.utc_offset_label(tz)})"
        builder.button(text=label, callback_data=SettingsCb(action="tz_set", value=tz))
    _back(builder)
    builder.adjust(2)
    return builder.as_markup()


def settings_month_days() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for day in range(1, 29):
        builder.button(text=str(day), callback_data=SettingsCb(action="msd_set", value=str(day)))
    _back(builder)
    builder.adjust(7)
    return builder.as_markup()


def settings_categories() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=texts.BTN_ADD, callback_data=SettingsCb(action="cat_add"))
    builder.button(text=texts.BTN_ADD_INCOME, callback_data=SettingsCb(action="cat_add_income"))
    builder.button(text=texts.BTN_RENAME, callback_data=SettingsCb(action="cat_ren"))
    builder.button(text=texts.BTN_ARCHIVE, callback_data=SettingsCb(action="cat_arch"))
    _back(builder)
    builder.adjust(1)
    return builder.as_markup()


def settings_category_pick(categories: list[Category], action: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category in categories:
        builder.button(
            text=f"{category.emoji} {category.name}".strip(),
            callback_data=SettingsCb(action=action, value=str(category.id)),
        )
    _back(builder, "cats")
    builder.adjust(2)
    return builder.as_markup()


def settings_currency() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in ONBOARDING_CURRENCIES:
        builder.button(text=code, callback_data=SettingsCb(action="set", value=code))
    builder.button(text=texts.CURRENCY_OTHER, callback_data=SettingsCb(action="other"))
    builder.button(text=texts.BTN_CANCEL, callback_data=SettingsCb(action="menu"))
    builder.adjust(4, 2)
    return builder.as_markup()


def confirm_recalc(code: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=texts.BTN_RECALC, callback_data=SettingsCb(action="confirm", value=code))
    builder.button(text=texts.BTN_CANCEL, callback_data=SettingsCb(action="menu"))
    builder.adjust(2)
    return builder.as_markup()


def allocation_card(allocation_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=texts.BTN_DELETE, callback_data=AllocationCb(action="del", id=allocation_id)
    )
    return builder.as_markup()


def families(spaces: list[Space]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for space in spaces:
        builder.button(text=space.name, callback_data=FamilyCb(space_id=space.id))
    builder.adjust(1)
    return builder.as_markup()


def topic_here() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=texts.BTN_TOPIC_HERE, callback_data=TopicCb())
    return builder.as_markup()
