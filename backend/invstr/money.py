from decimal import ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal

_CASH = Decimal("0.01")
_PX = Decimal("0.0001")
_QTY = Decimal("0.0001")
QTY_STEP = _QTY  # the smallest share amount: shares are kept to 4 decimal places


def D(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def cash(x) -> Decimal:
    return D(x).quantize(_CASH, rounding=ROUND_HALF_UP)


def px(x) -> Decimal:
    return D(x).quantize(_PX, rounding=ROUND_HALF_UP)


def qty(x) -> Decimal:
    """A share count: 4 decimal places, rounded down so a count never grows."""
    return D(x).quantize(_QTY, rounding=ROUND_DOWN)


def whole(x) -> Decimal:
    """A share count from a rule or limit: a whole number of shares, rounded down, never negative."""
    return max(Decimal(0), D(x).quantize(Decimal(1), rounding=ROUND_FLOOR))


def is_qty(x) -> bool:
    """True when x is a finite share count with at most 4 decimal places."""
    d = D(x)
    return d.is_finite() and d == d.quantize(_QTY, rounding=ROUND_DOWN)


def qty_str(x) -> str:
    """For messages: 10.5000 -> "10.5", 10.0000 -> "10"."""
    s = format(D(x), "f")
    return s.rstrip("0").rstrip(".") if "." in s else s
