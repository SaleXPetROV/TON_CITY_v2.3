"""GRAM precision at the boundary with legacy BSON doubles."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR

UNIT = Decimal("0.000001")


def number(value):
    try:
        n = Decimal(str(value))
    except (ValueError, InvalidOperation) as exc:
        raise ValueError("invalid_amount") from exc
    if not n.is_finite() or n < 0 or n > Decimal("9223372036854.775807"):
        raise ValueError("invalid_amount")
    return n


def debit(value):
    n = number(value)
    if n <= 0:
        raise ValueError("non_positive_amount")
    return n.quantize(UNIT, rounding=ROUND_CEILING)


def credit(value):
    return number(value).quantize(UNIT, rounding=ROUND_FLOOR)


def micros(value):
    """Canonical integer for amounts which are already whole microGRAMs."""
    n = number(value)
    if n != credit(n):
        raise ValueError("fractional_microgram")
    return int(n * 1_000_000)


def grams(units):
    if type(units) is not int or units < 0 or units > 2**63 - 1:
        raise ValueError("invalid_micrograms")
    return Decimal(units).scaleb(-6)
