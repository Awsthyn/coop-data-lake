"""Argentine number and date formats for the dashboard: 1.234.567,8 and dd/mm/aaaa.

The functions take any value read from the lake (records are dict[str, object]) and show
"-" for what is missing.
"""

import math
from datetime import date, datetime
from decimal import Decimal

MISSING = "-"


def _float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float | Decimal):
        return float(value)
    try:
        return float(str(value))
    except ValueError:
        return None


def number(value: object, decimals: int = 0) -> str:
    """1234567.891 -> '1.234.567,89' (decimals=2); None -> '-'."""
    amount = _float(value)
    if amount is None:
        return MISSING
    text = f"{amount:,.{decimals}f}"
    if text.startswith("-") and not any(c in "123456789" for c in text):
        text = text[1:]  # no "-0"
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def kg(value: object) -> str:
    shown = number(value)
    return shown if shown == MISSING else f"{shown} kg"


def ars(value: object) -> str:
    shown = number(value)
    return shown if shown == MISSING else f"$ {shown}"


def percent(ratio: object, decimals: int = 1) -> str:
    """A ratio from 0 to 1 as a percentage: 0.891 -> '89,1 %'."""
    amount = _float(ratio)
    return MISSING if amount is None else f"{number(amount * 100, decimals)} %"


def points(value: object, decimals: int = 1) -> str:
    """A value already in percent: -2.96 -> '-3,0 %'."""
    shown = number(value, decimals)
    return shown if shown == MISSING else f"{shown} %"


def day(value: object) -> str:
    return value.strftime("%d/%m/%Y") if isinstance(value, date) else MISSING


def moment(value: object) -> str:
    return value.strftime("%d/%m/%Y %H:%M") if isinstance(value, datetime) else day(value)


def score(ratio: object) -> str:
    """A quality score, rounded down like the CLI: 0.99984 -> '99,9 %', never '100,0 %'."""
    amount = _float(ratio)
    if amount is None:
        return MISSING
    return f"{number(math.floor(1000 * amount + 1e-9) / 10, 1)} %"


def ars_short(value: object) -> str:
    """Large amounts for a metric tile: 110616123 -> '$ 110,6 millones'."""
    amount = _float(value)
    if amount is None:
        return MISSING
    if abs(amount) >= 1_000_000:
        return f"$ {number(amount / 1_000_000, 1)} millones"
    return ars(amount)


def value(item: object) -> str:
    """Any value of a silver or gold row, for display: numbers and dates in Argentine format."""
    if item is None:
        return MISSING
    if isinstance(item, bool):
        return "sí" if item else "no"
    if isinstance(item, int):
        return number(item)
    if isinstance(item, float | Decimal):
        whole = float(item).is_integer()
        return number(item, 0 if whole else 2)
    if isinstance(item, date):
        return moment(item)
    return str(item)


def ars_compact(value: object) -> str:
    """Amounts for a narrow metric tile: 110616123 -> '$ 110,6 M' (M = millones)."""
    amount = _float(value)
    if amount is None:
        return MISSING
    if abs(amount) >= 1_000_000:
        return f"$ {number(amount / 1_000_000, 1)} M"
    return ars(amount)
