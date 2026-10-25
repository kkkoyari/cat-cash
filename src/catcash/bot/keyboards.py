from aiogram.types import (
    ForceReply,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from catcash import i18n
from catcash.bot.callback_data import (
    AllocationCb,
    FamilyCb,
    LangCb,
    OnboardingCb,
    SettingsCb,
    TopicCb,
    TxCb,
)
from catcash.db.models import Category, Space
from catcash.i18n import Texts
from catcash.services import timeutil

ONBOARDING_CURRENCIES = ("RUB", "USD", "EUR", "GEL")


def onboarding_currency(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in ONBOARDING_CURRENCIES:
        builder.button(text=code, callback_data=OnboardingCb(action="cur", value=code))
    builder.button(text=t.CURRENCY_OTHER, callback_data=OnboardingCb(action="cur_other"))
    # язык определён автоматически — сменить его можно сразу, одной кнопкой (SPEC 16)
    builder.button(
        text=t.SWITCH_LANGUAGE, callback_data=LangCb(code=i18n.other(t.CODE), onboarding=True)
    )
    builder.adjust(4, 1, 1)
    return builder.as_markup()


def onboarding_timezone(guessed: str, t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.TZ_YES, callback_data=OnboardingCb(action="tz", value=guessed))
    builder.button(text=t.TZ_LIST, callback_data=OnboardingCb(action="tz_list"))
    builder.adjust(2)
    return builder.as_markup()


def timezone_list() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for tz in timeutil.POPULAR_TIMEZONES:
        label = f"{tz.split('/')[-1].replace('_', ' ')} ({timeutil.utc_offset_label(tz)})"
        builder.button(text=label, callback_data=OnboardingCb(action="tz", value=tz))
    builder.adjust(2)
    return builder.as_markup()


def request_location(t: Texts) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t.SEND_LOCATION, request_location=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def force_reply(placeholder: str | None = None) -> ForceReply:
    return ForceReply(force_reply=True, input_field_placeholder=placeholder)


def transaction_card(tx_id: int, t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_EDIT, callback_data=TxCb(action="edit", id=tx_id))
    builder.button(text=t.BTN_DELETE, callback_data=TxCb(action="del", id=tx_id))
    builder.adjust(2)
    return builder.as_markup()


def transaction_categories(
    tx_id: int, categories: list[Category], t: Texts
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category in categories:
        builder.button(
            text=f"{category.emoji} {category.name}".strip(),
            callback_data=TxCb(action="cat", id=tx_id, category_id=category.id),
        )
    builder.button(text=t.BTN_CANCEL, callback_data=TxCb(action="cancel", id=tx_id))
    builder.adjust(2)
    return builder.as_markup()


def settings_menu(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for text, action in (
        (t.BTN_CURRENCY, "cur"),
        (t.BTN_TIMEZONE, "tz"),
        (t.BTN_MONTH_DAY, "msd"),
        (t.BTN_BUDGET, "budget"),
        (t.BTN_CATEGORIES, "cats"),
        (t.BTN_ALERTS, "alerts"),
        (t.BTN_WEEKLY, "weekly"),
        (t.BTN_LANGUAGE, "lang"),
        (t.BTN_CLOSE, "close"),
    ):
        builder.button(text=text, callback_data=SettingsCb(action=action))
    builder.adjust(2)
    return builder.as_markup()


def _back(builder: InlineKeyboardBuilder, t: Texts, action: str = "menu") -> None:
    builder.button(text=t.BTN_BACK, callback_data=SettingsCb(action=action))


def settings_timezones(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for tz in timeutil.POPULAR_TIMEZONES:
        label = f"{tz.split('/')[-1].replace('_', ' ')} ({timeutil.utc_offset_label(tz)})"
        builder.button(text=label, callback_data=SettingsCb(action="tz_set", value=tz))
    _back(builder, t)
    builder.adjust(2)
    return builder.as_markup()


def settings_month_days(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for day in range(1, 29):
        builder.button(text=str(day), callback_data=SettingsCb(action="msd_set", value=str(day)))
    _back(builder, t)
    builder.adjust(7)
    return builder.as_markup()


def settings_categories(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_ADD, callback_data=SettingsCb(action="cat_add"))
    builder.button(text=t.BTN_ADD_INCOME, callback_data=SettingsCb(action="cat_add_income"))
    builder.button(text=t.BTN_RENAME, callback_data=SettingsCb(action="cat_ren"))
    builder.button(text=t.BTN_ARCHIVE, callback_data=SettingsCb(action="cat_arch"))
    _back(builder, t)
    builder.adjust(1)
    return builder.as_markup()


def settings_category_pick(
    categories: list[Category], action: str, t: Texts
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category in categories:
        builder.button(
            text=f"{category.emoji} {category.name}".strip(),
            callback_data=SettingsCb(action=action, value=str(category.id)),
        )
    _back(builder, t, "cats")
    builder.adjust(2)
    return builder.as_markup()


def settings_currency(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in ONBOARDING_CURRENCIES:
        builder.button(text=code, callback_data=SettingsCb(action="set", value=code))
    builder.button(text=t.CURRENCY_OTHER, callback_data=SettingsCb(action="other"))
    builder.button(text=t.BTN_CANCEL, callback_data=SettingsCb(action="menu"))
    builder.adjust(4, 2)
    return builder.as_markup()


def confirm_recalc(code: str, t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_RECALC, callback_data=SettingsCb(action="confirm", value=code))
    builder.button(text=t.BTN_CANCEL, callback_data=SettingsCb(action="menu"))
    builder.adjust(2)
    return builder.as_markup()


def allocation_card(allocation_id: int, t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_DELETE, callback_data=AllocationCb(action="del", id=allocation_id))
    return builder.as_markup()


def families(spaces: list[Space]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for space in spaces:
        builder.button(text=space.name, callback_data=FamilyCb(space_id=space.id))
    builder.adjust(1)
    return builder.as_markup()


def topic_here(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_TOPIC_HERE, callback_data=TopicCb())
    return builder.as_markup()


def language_choice() -> InlineKeyboardMarkup:
    """/lang и /settings → Язык: подписи — каждая на своём языке."""
    builder = InlineKeyboardBuilder()
    for x in i18n.all_texts():
        builder.button(text=x.NAME, callback_data=LangCb(code=x.CODE))
    builder.adjust(2)
    return builder.as_markup()


def main_menu(t: Texts) -> ReplyKeyboardMarkup:
    """Нижнее меню — только в личке (SPEC 16)."""
    rows = [
        (t.MENU_BUDGET, t.MENU_REPORT),
        (t.MENU_LAST, t.MENU_CATEGORIES),
        (t.MENU_FAMILIES, t.MENU_SETTINGS),
        (t.MENU_LANGUAGE,),
    ]
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=text) for text in row] for row in rows],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=t.MENU_PLACEHOLDER,
    )


def chat_menu(chat_type: str, t: Texts) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    """В личке — нижнее меню; в группе нижней клавиатуры нет (мешает переписке), только «/»."""
    return main_menu(t) if chat_type == "private" else ReplyKeyboardRemove()
