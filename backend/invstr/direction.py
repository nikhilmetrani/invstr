"""Long and short: the sign flip and the mirrored stop and target rules, in one place."""
from decimal import Decimal

from invstr.money import cash, px

LONG = "LONG"
SHORT = "SHORT"

OPEN_SIDE = {"LONG": "BUY", "SHORT": "SHORT"}
CLOSE_SIDE = {"LONG": "SELL", "SHORT": "COVER"}
DIRECTION_OF = {"BUY": "LONG", "SELL": "LONG", "SHORT": "SHORT", "COVER": "SHORT"}
OPENING_SIDES = ("BUY", "SHORT")
CLOSING_SIDES = ("SELL", "COVER")


def sign(direction: str) -> int:
    return -1 if direction == SHORT else 1


def market_value(direction: str, shares: Decimal, price: Decimal) -> Decimal:
    """Signed value: negative for a short (the liability)."""
    return cash(sign(direction) * shares * price)


def gain(direction: str, shares: Decimal, avg_cost: Decimal, price: Decimal) -> Decimal:
    """Unrounded gain of a position at a price."""
    return sign(direction) * (price - avg_cost) * shares


def unrealized(direction: str, shares: Decimal, avg_cost: Decimal, price: Decimal) -> Decimal:
    return cash(gain(direction, shares, avg_cost, price))


def stop_hit(direction: str, low: Decimal, high: Decimal, stop: Decimal) -> bool:
    return high >= stop if direction == SHORT else low <= stop


def stop_fill(direction: str, open_: Decimal, stop: Decimal) -> Decimal:
    return max(open_, stop) if direction == SHORT else min(open_, stop)


def target_hit(direction: str, low: Decimal, high: Decimal, target: Decimal) -> bool:
    return low <= target if direction == SHORT else high >= target


def target_fill(direction: str, open_: Decimal, target: Decimal) -> Decimal:
    return min(open_, target) if direction == SHORT else max(open_, target)


def stop_from_pct(price: Decimal, pct: Decimal, direction: str = LONG) -> Decimal:
    return px(price * (1 - sign(direction) * pct / 100))
