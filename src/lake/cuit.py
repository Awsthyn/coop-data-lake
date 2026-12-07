"""CUIT check digit (modulo 11).

Algorithm as published by the tax agency (ARCA, formerly AFIP): multiply the first ten digits
by 5, 4, 3, 2, 7, 6, 5, 4, 3, 2, add them up and take the remainder modulo 11. The check digit
is 11 minus the remainder, with 11 -> 0. A result of 10 has no valid check digit for that prefix
(the agency assigns a different prefix instead). To be verified against the official source
before quoting it in a report (docs/PRUEBAS-DE-AUDITORIA.md, AUD-06).
"""

WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)


def check_digit(first_ten: str) -> int | None:
    """Check digit for the first ten digits, or None when no digit is valid."""
    if len(first_ten) != 10 or not first_ten.isdigit():
        raise ValueError(f"expected 10 digits, got {first_ten!r}")
    total = sum(int(d) * w for d, w in zip(first_ten, WEIGHTS, strict=True))
    digit = 11 - total % 11
    if digit == 11:
        return 0
    if digit == 10:
        return None
    return digit


def digits_only(raw: str) -> str:
    """Keep only the digits of a CUIT written as '20-12345678-3', '20 12345678 3', etc."""
    return "".join(ch for ch in raw if ch.isdigit())


def is_valid(raw: str) -> bool:
    """True if the CUIT has 11 digits (ignoring separators) and a correct check digit."""
    digits = digits_only(raw)
    if len(digits) != 11:
        return False
    expected = check_digit(digits[:10])
    return expected is not None and expected == int(digits[10])


def build(prefix: int, number: int) -> str | None:
    """11-digit CUIT for a prefix and an 8-digit number, or None if no check digit is valid."""
    first_ten = f"{prefix:02d}{number:08d}"
    digit = check_digit(first_ten)
    return None if digit is None else f"{first_ten}{digit}"


def with_dashes(cuit: str) -> str:
    """'20881234563' -> '20-88123456-3'."""
    return f"{cuit[:2]}-{cuit[2:10]}-{cuit[10:]}"
