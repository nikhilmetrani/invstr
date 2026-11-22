from decimal import ROUND_HALF_UP, Decimal

_CASH = Decimal("0.01")
_PX = Decimal("0.0001")


def D(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def cash(x) -> Decimal:
    return D(x).quantize(_CASH, rounding=ROUND_HALF_UP)


def px(x) -> Decimal:
    return D(x).quantize(_PX, rounding=ROUND_HALF_UP)
