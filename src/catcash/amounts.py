"""Суммы выражением: «100+50+200» → 350 (SPEC 7.4, 8.10). Без eval — только числа, «+» и «−».

Число — цифры с пробелами-разделителями тысяч («40 000») и до двух знаков после точки
или запятой («20,5», «3.75»). Скобок, умножения и деления нет.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

_NUMBER = re.compile(r"\d[\d \u00a0]*(?:[.,]\d{1,2})?")
# «+» и минус: дефис, знак минуса или короткое тире — как пишут на телефоне
_SPLIT = re.compile(r"\s*([+\-\u2212\u2013])\s*")

# Выражение в свободном тексте траты — только через «+»: минус в тексте — это даты
# («2026-10-13», «13-10») и диапазоны («100-200»). Перед числом нет буквы, цифры или знака.
_SUM_IN_TEXT = re.compile(
    r"(?<![\w.,])(\d+(?:[.,]\d{1,2})?(?:\s*\+\s*\d+(?:[.,]\d{1,2})?)+)(?!\w|[.,]\d)"
)


def _number(text: str) -> Decimal | None:
    if not _NUMBER.fullmatch(text):
        return None
    return Decimal(re.sub(r"[ \u00a0]", "", text).replace(",", "."))


def evaluate(text: str) -> Decimal | None:
    """«100 + 50 − 20,5» → 129.50; «40 000» → 40000. None — не выражение из чисел, + и −.

    Результат может быть отрицательным — допустим ли он, решает вызывающий.
    """
    parts = _SPLIT.split(text.strip())
    if not parts or not parts[0]:
        return None
    total = _number(parts[0])
    if total is None:
        return None
    for sign, operand in zip(parts[1::2], parts[2::2], strict=True):
        value = _number(operand)
        if value is None:
            return None
        total = total + value if sign == "+" else total - value
    return total.quantize(CENT, ROUND_HALF_UP)


def _sum(match: re.Match[str]) -> str:
    value = evaluate(match.group(1))
    assert value is not None  # регулярка пропускает только числа и «+»
    return format(value.normalize(), "f")  # 150.00 → «150», 5.50 → «5.5»


def expand_sums(text: str) -> str:
    """«такси 100+50» → «такси 150», «+100+50 еда» → «+150 еда» — перед разбором моделью:
    готовую сумму модель не ошибётся сложить.
    """
    return _SUM_IN_TEXT.sub(_sum, text)
