from aiogram.filters.callback_data import CallbackData


class OnboardingCb(CallbackData, prefix="ob"):
    """action: ok, cur_menu, cur (value=код), cur_other, tz_list, tz (value=IANA)."""

    action: str
    value: str = ""


class TxCb(CallbackData, prefix="tx"):
    """Кнопки карточки (SPEC 8.6, specs/v2 В7): edit — меню правки, cancel — назад к карточке,
    del; types / settype (value=intent); cats / cat (category_id) / newcat; amount;
    curs / setcur (value=код) / curother; enable / nosuggest (category_id) — предложение
    включить категорию каталога (В9)."""

    action: str
    id: int
    category_id: int = 0
    value: str = ""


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


class BudgetSuggestCb(CallbackData, prefix="bs"):
    """Бюджет по тратам (specs/v2 В12). action: save, edit, no."""

    action: str


class BalanceCb(CallbackData, prefix="bl"):
    """Сверка баланса (specs/v2.md В19). action: income, expense, adjust, cancel;
    target — сколько денег на самом деле, в базовой валюте."""

    action: str
    target: str


class ClarifyCb(CallbackData, prefix="cl"):
    """Кнопка-ответ на переспрос (specs/v2.md, В10). kind: type (value=expense/income),
    category (value=category_id). Сам переспрос — сообщение с кнопкой."""

    kind: str
    value: str
