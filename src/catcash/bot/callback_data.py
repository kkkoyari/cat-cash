from aiogram.filters.callback_data import CallbackData


class OnboardingCb(CallbackData, prefix="ob"):
    """action: cur (value=код), cur_other, tz (value=IANA), tz_list."""

    action: str
    value: str = ""


class TxCb(CallbackData, prefix="tx"):
    """action: edit, cat (category_id), cancel, del — кнопки карточки транзакции (SPEC 8.6)."""

    action: str
    id: int
    category_id: int = 0
