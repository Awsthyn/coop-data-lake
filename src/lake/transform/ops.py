"""The closed list of contract transformations, applied to one text value.

Values travel as text (or None when empty) until the common format types them. A failure
raises `InvalidValueError` with the quarantine reason. `fill_down` needs the previous row, so
the engine applies it before these per-value steps.
"""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from lake.contracts import (
    Extract,
    FillDown,
    MapValues,
    ParseDate,
    ParseNumber,
    Strip,
    Transform,
    Unit,
    Upper,
)
from lake.quality.schema import InvalidValueError

KG_PER_TONNE = Decimal(1000)


def _decimal(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise InvalidValueError("numero_invalido", text) from None
    if not value.is_finite():
        raise InvalidValueError("numero_invalido", text)
    return value


def _plain(value: Decimal) -> str:
    """Decimal as plain text, without exponent or trailing zeros: 28540, 13.4."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def parse_number(text: str, miles: str | None, decimal: str) -> str:
    cleaned = text.strip()
    if miles is not None:
        cleaned = cleaned.replace(miles, "")
    if decimal != ".":
        cleaned = cleaned.replace(decimal, ".")
    cleaned = cleaned.replace(" ", "")
    if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", cleaned):
        raise InvalidValueError("numero_invalido", text)
    return _plain(_decimal(cleaned))


def parse_date(text: str, formats: list[str]) -> str:
    cleaned = text.strip()
    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    raise InvalidValueError("fecha_invalida", text)


def apply(transform: Transform, value: str | None) -> str | None:
    """One transformation on one value; empty values pass through untouched."""
    if value is None:
        return None
    match transform:
        case Strip():
            return value.strip()
        case Upper():
            return value.upper()
        case ParseDate():
            return parse_date(value, transform.formatos)
        case ParseNumber():
            return parse_number(value, transform.miles, transform.decimal)
        case Unit():
            number = _decimal(value.strip())
            if transform.de == transform.a:
                return _plain(number)
            factor = KG_PER_TONNE if transform.de == "t" else 1 / KG_PER_TONNE
            return _plain(number * factor)
        case MapValues():
            return transform.valores.get(value, value)
        case Extract():
            found = re.search(transform.patron, value)
            if found is None or found.group("valor") is None:
                raise InvalidValueError("valor_no_reconocido", value)
            return found.group("valor")
        case FillDown():
            return value


def apply_all(transforms: list[Transform], value: str | None) -> str | None:
    for transform in transforms:
        value = apply(transform, value)
        if value is not None and value.strip() == "":
            value = None
    return value
