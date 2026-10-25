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


class SettingsCb(CallbackData, prefix="st"):
    """action: cur, set (value=код), other, confirm (value=код), menu, close (SPEC 8.10)."""

    action: str
    value: str = ""


class AllocationCb(CallbackData, prefix="al"):
    """action: del — кнопка карточки добавки (SPEC 8.6)."""

    action: str
    id: int


class FamilyCb(CallbackData, prefix="fam"):
    """Выбор семейного спейса в /family (SPEC 8.9)."""

    space_id: int


class TopicCb(CallbackData, prefix="tp"):
    """Кнопка «Вести учёт в этом топике» (SPEC 14.2): топик берётся из сообщения с кнопкой."""

    action: str = "here"


class LangCb(CallbackData, prefix="lg"):
    """Выбор языка (SPEC 16); onboarding — кнопка в первом сообщении онбординга."""

    code: str
    onboarding: bool = False
