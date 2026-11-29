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


def signed_shares(side: str, shares: Decimal) -> Decimal:
    """A trade's change to the signed holding: BUY and COVER add, SELL and SHORT take away."""
    return shares if side in ("BUY", "COVER") else -shares


def closing_pct(t) -> Decimal | None:
    """A closing trade's realized P&L as a % of `avg_cost x shares` (both directions); None
    for opening trades and trades without a stored avg_cost."""
    if t.side not in CLOSING_SIDES or t.realized_pnl is None or not t.avg_cost or not t.shares:
        return None
    return t.realized_pnl / (t.avg_cost * t.shares) * 100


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


def short_margin(price: Decimal, shares: Decimal, margin_pct: Decimal) -> Decimal:
    """The extra margin a short of `shares` at `price` locks: the proceeds' margin_pct, as
    the fill books it."""
    return cash(cash(price * shares) * margin_pct / 100)


def stop_from_pct(price: Decimal, pct: Decimal, direction: str = LONG) -> Decimal:
    return px(price * (1 - sign(direction) * pct / 100))
