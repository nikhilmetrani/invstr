from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from invstr.money import D, px, qty

_ZERO = D(0)


def stop_for(price: Decimal, stop_pct: Decimal) -> Decimal:
    return px(D(price) * (1 - D(stop_pct) / 100))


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
    stop_price: Decimal | None = None  # overrides stop_pct; must be below price


@dataclass(frozen=True)
class Sizing:
    shares: Decimal  # fractional, 4 decimal places, rounded down
    stop_price: Decimal
    max_loss_cad: Decimal
    cap_cad: Decimal
    by_risk: Decimal
    by_cap: Decimal
    limited_by: Literal["risk", "cap"]
    cost_cad: Decimal


def _floor_shares(amount: Decimal, per_share: Decimal) -> Decimal:
    return max(_ZERO, qty(amount / per_share))


def size_position(i: SizingInput) -> Sizing:
    stop = stop_for(i.price, i.stop_pct) if i.stop_price is None else px(i.stop_price)
    risk_per_share = i.price - stop
    if i.price <= 0 or risk_per_share <= 0:
        raise ValueError("price and price - stop must be positive")
    max_loss = i.portfolio_value_cad * i.risk_pct / 100
    cap = i.portfolio_value_cad * i.concentration_pct / 100
    by_risk = _floor_shares(max_loss - i.existing_planned_loss_cad, risk_per_share * i.fx_to_cad)
    by_cap = _floor_shares(cap - i.existing_exposure_cad, i.price * i.fx_to_cad)
    shares = min(by_risk, by_cap)
    return Sizing(
        shares=shares,
        stop_price=stop,
        max_loss_cad=max_loss,
        cap_cad=cap,
        by_risk=by_risk,
        by_cap=by_cap,
        limited_by="risk" if by_risk < by_cap else "cap",
        cost_cad=i.price * i.fx_to_cad * shares,
    )
