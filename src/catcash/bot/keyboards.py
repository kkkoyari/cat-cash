from aiogram.types import (
    ForceReply,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from catcash import i18n
from catcash.bot.callback_data import (
    AllocationCb,
    BalanceCb,
    BudgetSuggestCb,
    ClarifyCb,
    FamilyCb,
    LangCb,
    OnboardingCb,
    SettingsCb,
    TopicCb,
    TxCb,
)
from catcash.db.models import Category, Space, Transaction
from catcash.i18n import Texts
from catcash.services import timeutil

ONBOARDING_CURRENCIES = ("RUB", "USD", "EUR", "GEL")


def onboarding_currency(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in ONBOARDING_CURRENCIES:
        builder.button(text=code, callback_data=OnboardingCb(action="cur", value=code))
    builder.button(text=t.CURRENCY_OTHER, callback_data=OnboardingCb(action="cur_other"))
    builder.adjust(4, 1)
    return builder.as_markup()


def onboarding_confirm(t: Texts) -> InlineKeyboardMarkup:
    """Экран «Всё верно?»: подтвердить угаданные валюту и пояс одним нажатием (specs/v2 В2)."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_ALL_RIGHT, callback_data=OnboardingCb(action="ok"))
    builder.button(text=t.BTN_CHANGE_CURRENCY, callback_data=OnboardingCb(action="cur_menu"))
    builder.button(text=t.BTN_CHANGE_TIMEZONE, callback_data=OnboardingCb(action="tz_list"))
    # язык определён автоматически — сменить его можно сразу, одной кнопкой (SPEC 16)
    builder.button(
        text=t.SWITCH_LANGUAGE, callback_data=LangCb(code=i18n.other(t.CODE), onboarding=True)
    )
    builder.adjust(1, 2, 1)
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


def card_for(tx: Transaction, t: Texts) -> InlineKeyboardMarkup:
    """Кнопки карточки по типу записи: у корректировки баланса — только «Удалить» (В19)."""
    if tx.type == "ADJUSTMENT":
        builder = InlineKeyboardBuilder()
        builder.button(text=t.BTN_DELETE, callback_data=TxCb(action="del", id=tx.id))
        return builder.as_markup()
    return transaction_card(tx.id, t)


def suggestion(tx: Transaction, category: Category, t: Texts) -> InlineKeyboardMarkup:
    """Кнопки карточки и под ними предложение включить категорию каталога (specs/v2 В9)."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_EDIT, callback_data=TxCb(action="edit", id=tx.id))
    builder.button(text=t.BTN_DELETE, callback_data=TxCb(action="del", id=tx.id))
    builder.button(
        text=t.BTN_ENABLE_CATEGORY,
        callback_data=TxCb(action="enable", id=tx.id, category_id=category.id),
    )
    builder.button(
        text=t.BTN_NO_THANKS,
        callback_data=TxCb(action="nosuggest", id=tx.id, category_id=category.id),
    )
    builder.adjust(2, 2)
    return builder.as_markup()


def reconcile(target: str, diff_positive: bool, diff: str, t: Texts) -> InlineKeyboardMarkup:
    """Кнопки называют, что именно запишется: «💰 Записать доход 6 000 RUB» (specs/v2 В19)."""
    builder = InlineKeyboardBuilder()
    if diff_positive:
        builder.button(
            text=t.as_income(diff), callback_data=BalanceCb(action="income", target=target)
        )
    else:
        builder.button(
            text=t.as_expense(diff), callback_data=BalanceCb(action="expense", target=target)
        )
    builder.button(text=t.BTN_ADJUST_ONLY, callback_data=BalanceCb(action="adjust", target=target))
    builder.button(text=t.BTN_CANCEL, callback_data=BalanceCb(action="cancel", target=target))
    builder.adjust(1)
    return builder.as_markup()


def budget_suggestion(t: Texts, reconcile: bool = False) -> InlineKeyboardMarkup:
    """[Сохранить] [Изменить] [Не надо] под бюджетом по тратам (specs/v2 В12)."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_SAVE_BUDGET, callback_data=BudgetSuggestCb(action="save"))
    builder.button(text=t.BTN_EDIT_BUDGET, callback_data=BudgetSuggestCb(action="edit"))
    builder.button(text=t.BTN_NO_THANKS, callback_data=BudgetSuggestCb(action="no"))
    if reconcile:
        builder.button(text=t.BTN_RECONCILE, callback_data=BalanceCb(action="ask", target=""))
    builder.adjust(3, 1)
    return builder.as_markup()


def budget_actions(t: Texts) -> InlineKeyboardMarkup:
    """Кнопка под /budget: «⚖ Сверить баланс» (В19)."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_RECONCILE, callback_data=BalanceCb(action="ask", target=""))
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
    builder.button(text=t.BTN_NEW_CATEGORY, callback_data=TxCb(action="newcat", id=tx_id))
    builder.button(text=t.BTN_BACK_EDIT, callback_data=TxCb(action="edit", id=tx_id))
    builder.adjust(2)
    return builder.as_markup()


def edit_menu(tx: Transaction, t: Texts) -> InlineKeyboardMarkup:
    """Меню правки (specs/v2 В7): [Тип] [Категория] / [Сумма] [Валюта] / [↩ Готово]."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_EDIT_TYPE, callback_data=TxCb(action="types", id=tx.id))
    if tx.type != "DEBT":
        builder.button(text=t.BTN_EDIT_CATEGORY, callback_data=TxCb(action="cats", id=tx.id))
    builder.button(text=t.BTN_EDIT_AMOUNT, callback_data=TxCb(action="amount", id=tx.id))
    builder.button(text=t.BTN_EDIT_CURRENCY, callback_data=TxCb(action="curs", id=tx.id))
    builder.button(text=t.BTN_DONE, callback_data=TxCb(action="cancel", id=tx.id))
    if tx.type == "DEBT":
        builder.adjust(1, 2, 1)
    else:
        builder.adjust(2, 2, 1)
    return builder.as_markup()


def type_menu(tx: Transaction, t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    options = [
        ("expense", t.BTN_ANSWER_EXPENSE),
        ("income", t.BTN_ANSWER_INCOME),
        ("saving", t.BTN_ANSWER_SAVING),
        ("debt", t.BTN_ANSWER_DEBT),
        ("allocate", t.BTN_TO_BUDGET),
    ]
    current = {"EXPENSE": "expense", "INCOME": "income", "SAVING": "saving", "DEBT": "debt"}
    for intent, label in options:
        if intent != current.get(tx.type):
            builder.button(text=label, callback_data=TxCb(action="settype", id=tx.id, value=intent))
    builder.button(text=t.BTN_BACK_EDIT, callback_data=TxCb(action="edit", id=tx.id))
    builder.adjust(2)
    return builder.as_markup()


def currency_menu(tx: Transaction, codes: list[str], t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in codes:
        builder.button(text=code, callback_data=TxCb(action="setcur", id=tx.id, value=code))
    builder.button(text=t.BTN_OTHER_CURRENCY, callback_data=TxCb(action="curother", id=tx.id))
    builder.button(text=t.BTN_BACK_EDIT, callback_data=TxCb(action="edit", id=tx.id))
    builder.adjust(4, 1, 1)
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
        (t.BTN_REMINDER, "remind"),
        (t.BTN_LANGUAGE, "lang"),
        (t.BTN_CLOSE, "close"),
    ):
        builder.button(text=text, callback_data=SettingsCb(action=action))
    builder.adjust(2)
    return builder.as_markup()


REMINDER_HOURS = (20, 21, 22)


def settings_reminder(t: Texts) -> InlineKeyboardMarkup:
    """[Выкл] [20:00] [21:00] [22:00] (specs/v2 В13)."""
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_OFF, callback_data=SettingsCb(action="remind_set", value="off"))
    for hour in REMINDER_HOURS:
        builder.button(
            text=f"{hour}:00", callback_data=SettingsCb(action="remind_set", value=str(hour))
        )
    _back(builder, t)
    builder.adjust(4, 1)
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
    builder.button(text=t.BTN_ADD_FUND, callback_data=SettingsCb(action="cat_add_fund"))
    builder.button(text=t.BTN_RENAME, callback_data=SettingsCb(action="cat_ren"))
    builder.button(text=t.BTN_ARCHIVE, callback_data=SettingsCb(action="cat_arch"))
    builder.button(text=t.BTN_FROM_CATALOG, callback_data=SettingsCb(action="cat_catalog"))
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


def clarify_type(t: Texts) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t.BTN_ANSWER_EXPENSE, callback_data=ClarifyCb(kind="type", value="expense"))
    builder.button(text=t.BTN_ANSWER_INCOME, callback_data=ClarifyCb(kind="type", value="income"))
    builder.button(text=t.BTN_ANSWER_SAVING, callback_data=ClarifyCb(kind="type", value="saving"))
    builder.button(text=t.BTN_ANSWER_DEBT, callback_data=ClarifyCb(kind="type", value="debt"))
    builder.adjust(2)
    return builder.as_markup()


def clarify_categories(categories: list[Category]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category in categories:
        builder.button(
            text=f"{category.emoji} {category.name}".strip(),
            callback_data=ClarifyCb(kind="category", value=str(category.id)),
        )
    builder.adjust(2)
    return builder.as_markup()
