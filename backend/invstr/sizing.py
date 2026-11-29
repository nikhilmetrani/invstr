from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from invstr.direction import SHORT, stop_from_pct
from invstr.money import D, px, whole

_ZERO = D(0)


def stop_for(price: Decimal, stop_pct: Decimal, direction: str = "LONG") -> Decimal:
    return stop_from_pct(D(price), D(stop_pct), direction)


@dataclass(frozen=True)
class SizingInput:
    portfolio_value_cad: Decimal
    risk_pct: Decimal
    concentration_pct: Decimal
    stop_pct: Decimal
    price: Decimal
    fx_to_cad: Decimal
    existing_planned_loss_cad: Decimal = _ZERO
    existing_exposure_cad: Decimal = _ZERO
    stop_price: Decimal | None = None  # overrides stop_pct; below price (above for a short)
    direction: str = "LONG"
    short_room_cad: Decimal | None = None  # room under the short cap; adds a third cut


@dataclass(frozen=True)
class Sizing:
    shares: Decimal  # whole shares, rounded down
    stop_price: Decimal
    max_loss_cad: Decimal
    cap_cad: Decimal
    by_risk: Decimal
    by_cap: Decimal
    limited_by: Literal["risk", "cap", "short cap"]
    cost_cad: Decimal
    by_short: Decimal | None = None  # shares the short cap leaves room for; None: no cap


def _floor_shares(amount: Decimal, per_share: Decimal) -> Decimal:
    return whole(amount / per_share)


def size_position(i: SizingInput) -> Sizing:
    stop = stop_for(i.price, i.stop_pct, i.direction) if i.stop_price is None else px(i.stop_price)
    short = i.direction == SHORT
    risk_per_share = stop - i.price if short else i.price - stop
    if i.price <= 0 or risk_per_share <= 0:
        raise ValueError(
            "price and stop - price must be positive" if short else "price and price - stop must be positive"
        )
    max_loss = i.portfolio_value_cad * i.risk_pct / 100
    cap = i.portfolio_value_cad * i.concentration_pct / 100
    by_risk = _floor_shares(max_loss - i.existing_planned_loss_cad, risk_per_share * i.fx_to_cad)
    by_cap = _floor_shares(cap - i.existing_exposure_cad, i.price * i.fx_to_cad)
    shares = min(by_risk, by_cap)
    limited_by = "risk" if by_risk < by_cap else "cap"
    by_short = None
    if i.short_room_cad is not None:
        by_short = _floor_shares(i.short_room_cad, i.price * i.fx_to_cad)
        if by_short < shares:
            shares, limited_by = by_short, "short cap"
    return Sizing(
        shares=shares,
        stop_price=stop,
        max_loss_cad=max_loss,
        cap_cad=cap,
        by_risk=by_risk,
        by_cap=by_cap,
        limited_by=limited_by,
        cost_cad=i.price * i.fx_to_cad * shares,
        by_short=by_short,
    )
