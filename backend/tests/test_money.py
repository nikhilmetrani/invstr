from decimal import Decimal

from invstr.money import D, cash, px


def test_cash_rounds_half_up():
    assert cash("2.105") == Decimal("2.11")


def test_px_four_places():
    assert px(45.123456) == Decimal("45.1235")


def test_d_from_float_uses_str():
    assert D(0.1) == Decimal("0.1")
    assert D(3) == Decimal(3)
