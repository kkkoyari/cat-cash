from aiogram.filters.callback_data import CallbackData


class OnboardingCb(CallbackData, prefix="ob"):
    """action: cur (value=код), cur_other, tz (value=IANA), tz_list."""

    action: str
    value: str = ""
