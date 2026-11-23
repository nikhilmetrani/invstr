"""Day-trading orders: bracket buys (stop and target attached), sell now, cancel.

Orders are paper only and fill in `day/engine.py` on a later 1-minute bar. Times are naive UTC.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import DaySettings, account_settings, day_settings, get_account
from invstr.calendar import next_session_day, session_close_ts, session_open_ts
from invstr.day.data import load_minutes, local_date
from invstr.day.events import log
from invstr.day.limits import NO_RATE, check_limits, est_cost_cad, latest_price, max_size_shares
from invstr.day.rules import StopSpec, TargetSpec, level_value
from invstr.models import DayOrder, Position, Strategy, Symbol
from invstr.money import D, cash, is_qty, px, qty_str
from invstr.paper.valuation import account_value, fx_on_or_before
from invstr.sizing import SizingInput, size_position, stop_for

FALLBACK_STOP_PCT = Decimal(1)
SELL_REASONS = ("MANUAL", "RULE", "LIMIT")
DEFAULT_OR_MINUTES = 5


@dataclass(frozen=True)
class BracketRequest:
    """A bracket buy ticket. shares None means: size from the account's risk per trade."""

    symbol_id: int
    shares: Decimal | None
    risk_sized: bool
    order_type: Literal["MARKET", "LIMIT"]
    limit_price: Decimal | None
    stop: StopSpec
    target: TargetSpec
    strategy_id: int | None = None
    note: str = ""

    def __post_init__(self):
        if self.order_type not in ("MARKET", "LIMIT"):
            raise ValueError("order_type must be MARKET or LIMIT")
        if self.order_type == "LIMIT":
            if self.limit_price is None or not D(self.limit_price) > 0:
                raise ValueError("a limit order needs a limit price above 0")
        elif self.limit_price is not None:
            raise ValueError("a market order takes no limit price")
        if self.shares is None:
            if not self.risk_sized:
                raise ValueError("type the shares or size them from the risk per trade")
        elif not (is_qty(self.shares) and D(self.shares) > 0):
            raise ValueError("shares must be above 0 with at most 4 decimal places")


def check_buy(s: Session, account_id: int, *, at: datetime, symbol_id: int,
              est_cost_cad: Decimal, settings: DaySettings) -> str | None:
    """The first account limit a buy placed at `at` would break, in plain words, or None.
    Checks in order: no buys after, daily loss, trades per day, open positions, size per
    position, cash. Per-day limits count the order on its fill_after session date."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError(f"symbol {symbol_id} not found")
    day = local_date(fill_after_for(sym.currency, at))
    return check_limits(s, account_id, at=at, day=day, sym=sym, est_cost_cad=est_cost_cad,
                        settings=settings)


def fill_after_for(currency: str, at: datetime) -> datetime:
    """The first bar an order placed at `at` may fill on: the open before it, the next minute
    during the session, else (after the close, a weekend or a holiday) the next session's
    open. The session date of this bar is the day the order counts toward."""
    day = local_date(at)
    open_, close = session_open_ts(currency, day), session_close_ts(currency, day)
    if open_ is not None:
        if at < open_:
            return open_
        nxt = at.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if nxt < close:
            return nxt
    return session_open_ts(currency, next_session_day(currency, day))


def _or_minutes(s: Session, strategy_id: int | None) -> int:
    """Opening-range minutes from the strategy's or_high/or_low rules, else 5."""
    if strategy_id is None:
        return DEFAULT_OR_MINUTES
    st = s.get(Strategy, strategy_id)
    if st is None:
        raise LookupError(f"strategy {strategy_id} not found")
    d = st.definition or {}
    for c in [*d.get("buy_all", []), *d.get("sell_any", [])]:
        for side in ("left", "right"):
            op = c.get(side) or {}
            if op.get("indicator") in ("or_high", "or_low"):
                return int(op["params"]["minutes"])
    return DEFAULT_OR_MINUTES


def _spec_json(spec, or_minutes: int) -> dict:
    out = spec.model_dump()
    if getattr(spec, "level", None) in ("or_low", "or_high"):
        out["or_minutes"] = or_minutes
    return out


def stop_from_spec(spec: dict, price: Decimal, df: pd.DataFrame | None) -> Decimal | None:
    """The stop for a buy at `price` from a stored stop spec; a LEVEL is read from `df` (the
    session's bars before the fill). None when the level is not usable (no bars, NaN, or not
    below the price): the caller falls back to a 1% stop."""
    if spec["kind"] == "PCT":
        return stop_for(price, D(spec["pct"]))
    if spec["kind"] == "PRICE":
        stop = px(D(spec["price"]))
        return stop if 0 < stop < price else None
    if df is None:
        return None
    level = level_value(spec["level"], df, spec.get("or_minutes", DEFAULT_OR_MINUTES))
    if math.isnan(level):
        return None
    stop = px(D(level) * (1 - D(spec.get("buffer_pct", 0)) / 100))
    return stop if 0 < stop < price else None


def _estimated_stop(s: Session, spec: StopSpec | DayOrder, sym: Symbol, price: Decimal,
                    at: datetime, fill_after: datetime, or_minutes: int) -> Decimal:
    open_ = session_open_ts(sym.currency, local_date(fill_after))
    df = load_minutes(s, sym.id, open_, at + timedelta(seconds=1))
    json = spec.stop if isinstance(spec, DayOrder) else _spec_json(spec, or_minutes)
    stop = stop_from_spec(json, price, df)
    return stop_for(price, FALLBACK_STOP_PCT) if stop is None else stop


def _risk_shares(s: Session, account_id: int, req: BracketRequest, sym: Symbol,
                 price: Decimal, at: datetime, fill_after: datetime, settings: DaySettings,
                 or_minutes: int) -> Decimal:
    """Shares sized from the account's risk per trade, capped so the estimated cost (with
    slippage and commission) fits the max size per position."""
    day = local_date(at)
    fx = fx_on_or_before(s, day)
    if sym.currency == "USD" and fx is None:
        raise ValueError(f"{NO_RATE}; type the shares")
    rate = fx.rate if sym.currency == "USD" else Decimal(1)
    total = account_value(s, day, fx, account_id=account_id).total_cad
    acc = account_settings(s, account_id)
    sizing = size_position(SizingInput(
        portfolio_value_cad=total, risk_pct=acc.risk_pct,
        concentration_pct=settings.max_position_pct, stop_pct=FALLBACK_STOP_PCT, price=price,
        fx_to_cad=rate,
        stop_price=_estimated_stop(s, req.stop, sym, price, at, fill_after, or_minutes)))
    shares = min(sizing.shares, max_size_shares(
        price, total_cad=total, max_pct=settings.max_position_pct, rate=rate,
        slippage_pct=settings.slippage_pct, commission=cash(acc.commission_per_trade)))
    if shares <= 0:
        raise ValueError("the risk per trade buys less than 0.0001 share")
    return shares


def _est_cost_cad(s: Session, account_id: int, sym: Symbol, shares: Decimal, price: Decimal,
                  at: datetime, settings: DaySettings) -> Decimal:
    """The buy's estimated cost in CAD (0 for a USD stock with no rate: check_buy refuses it
    first)."""
    fx = fx_on_or_before(s, local_date(at))
    rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else Decimal(0))
    return est_cost_cad(price, shares, rate=rate, slippage_pct=settings.slippage_pct,
                        commission=cash(account_settings(s, account_id).commission_per_trade))


def buy_fill_price(base: Decimal, slippage_pct: Decimal) -> Decimal:
    """The price a buy fills at: `base` plus slippage."""
    return px(base * (1 + slippage_pct / 100))


def target_from_spec(spec: dict, price: Decimal, stop: Decimal) -> Decimal | None:
    """The target for a fill at `price` with `stop`, from a PCT, R or PRICE spec (a PRICE at or
    below the fill gives None); None for NONE and for a LEVEL (read from the session's bars at the fill)."""
    if spec["kind"] == "PCT":
        return px(price * (1 + D(spec["pct"]) / 100))
    if spec["kind"] == "R":
        return px(price + D(spec["r"]) * (price - stop))
    if spec["kind"] == "PRICE":
        target = px(D(spec["price"]))
        return target if target > price else None
    return None


@dataclass(frozen=True)
class BracketEstimate:
    shares: Decimal
    est_cost_cad: Decimal
    fill_price: Decimal
    stop: Decimal
    target: Decimal | None
    risk_cad: Decimal
    warnings: list[str]


def estimate_bracket(s: Session, order: DayOrder, *, at: datetime) -> BracketEstimate:
    """What a placed bracket order is expected to fill at, with its stop, target and the money
    at risk (CAD). A LEVEL stop or target is estimated from the bars so far (stop) or left
    unset (target) with a warning."""
    sym = s.get(Symbol, order.symbol_id)
    settings = day_settings(s, order.account_id)
    price = order.limit_price if order.order_type == "LIMIT" else latest_price(s, sym.id, at)
    fill = buy_fill_price(price, settings.slippage_pct)
    stop = _estimated_stop(s, order, sym, fill, at, fill_after_for(sym.currency, at),
                           _or_minutes(s, order.strategy_id))
    fx = fx_on_or_before(s, local_date(at))
    rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else None)
    if rate is None:  # place_bracket refuses a USD stock with no rate first
        raise ValueError(NO_RATE)
    warnings = []
    if order.target["kind"] == "LEVEL":
        warnings.append("the target is a price level; it is set when the order fills")
    if order.stop["kind"] == "LEVEL":
        warnings.append("the stop is a price level; it is set when the order fills")
    if order.stop["kind"] == "PRICE" and D(order.stop["price"]) >= fill:
        warnings.append("the stop price is not below the expected fill; a 1% stop is used")
    if order.target["kind"] == "PRICE" and D(order.target["price"]) <= fill:
        warnings.append("the target price is not above the expected fill; there is no target")
    commission = cash(account_settings(s, order.account_id).commission_per_trade)
    return BracketEstimate(
        shares=order.shares, est_cost_cad=cash((fill * order.shares + commission) * rate),
        fill_price=fill, stop=stop, target=target_from_spec(order.target, fill, stop),
        risk_cad=cash((fill - stop) * order.shares * rate), warnings=warnings)


def place_bracket(s: Session, account_id: int, req: BracketRequest, *, at: datetime) -> DayOrder:
    """A PENDING bracket buy filling on the next bar after `at`. Flushes."""
    acc = get_account(s, account_id)
    if acc.kind not in ("DAY", "REPLAY"):
        raise ValueError("bracket orders are for day-trading accounts only")
    settings = day_settings(s, account_id)
    sym = s.get(Symbol, req.symbol_id)
    if sym is None:
        raise LookupError(f"symbol {req.symbol_id} not found")
    fill_after = fill_after_for(sym.currency, at)
    or_minutes = _or_minutes(s, req.strategy_id)
    price = px(req.limit_price) if req.order_type == "LIMIT" else latest_price(s, sym.id, at)
    if price is None:
        raise ValueError(f"no price for {sym.ticker} yet")
    if req.shares is None:
        reason = check_buy(s, account_id, at=at, symbol_id=sym.id, est_cost_cad=Decimal(0),
                           settings=settings)
        if reason:  # a limit already reached says so, rather than a sizing problem
            raise ValueError(reason)
        shares = _risk_shares(s, account_id, req, sym, price, at, fill_after, settings,
                              or_minutes)
    else:
        shares = req.shares
    reason = check_buy(s, account_id, at=at, symbol_id=sym.id,
                       est_cost_cad=_est_cost_cad(s, account_id, sym, shares, price, at,
                                                  settings),
                       settings=settings)
    if reason:
        raise ValueError(reason)
    order = DayOrder(
        account_id=account_id, strategy_id=req.strategy_id, symbol_id=sym.id, side="BUY",
        shares=shares, order_type=req.order_type,
        limit_price=None if req.limit_price is None else px(req.limit_price),
        stop=_spec_json(req.stop, or_minutes), target=_spec_json(req.target, or_minutes),
        status="PENDING", placed_at=at, fill_after=fill_after, note=req.note)
    s.add(order)
    s.flush()
    return order


def cancel_day_order(s: Session, account_id: int, order_id: int,
                     at: datetime | None = None) -> DayOrder:
    """Cancel a PENDING order of the account; the event is logged at `at` (default now).
    Flushes."""
    order = s.get(DayOrder, order_id)
    if order is None or order.account_id != account_id:
        raise LookupError(f"order {order_id} not found")
    if order.status != "PENDING":
        raise ValueError(f"order {order_id} is {order.status.lower()}, not pending")
    order.status = "CANCELLED"
    order.note = "cancelled"
    ticker = s.get(Symbol, order.symbol_id).ticker
    log(s, at=at or datetime.now(UTC).replace(tzinfo=None), kind="INFO", account_id=account_id,
        strategy_id=order.strategy_id, symbol_id=order.symbol_id,
        text=f"Cancelled {ticker} {order.side.lower()} {qty_str(order.shares)}")
    return order


def sell_now(s: Session, account_id: int, position_id: int, *, at: datetime,
             reason: str = "MANUAL") -> DayOrder:
    """A PENDING SELL MARKET order for the whole position, filling on the next bar with trade
    reason `reason`: MANUAL (the owner), RULE (a strategy's sell rule) or LIMIT (the daily
    loss limit's "also sell everything"). Flushes."""
    if reason not in SELL_REASONS:
        raise ValueError(f"unknown sell reason {reason!r}")
    pos = s.get(Position, position_id)
    if pos is None or pos.account_id != account_id:
        raise LookupError(f"position {position_id} not found")
    if pos.status != "OPEN":
        raise ValueError(f"position {position_id} is not open")
    if s.scalar(select(DayOrder.id).where(
            DayOrder.position_id == pos.id, DayOrder.side == "SELL",
            DayOrder.status == "PENDING").limit(1)) is not None:
        raise ValueError(f"position {position_id} already has a pending sell")
    sym = s.get(Symbol, pos.symbol_id)
    order = DayOrder(
        account_id=account_id, strategy_id=pos.strategy_id, symbol_id=pos.symbol_id,
        side="SELL", shares=pos.shares, order_type="MARKET", position_id=pos.id,
        status="PENDING", placed_at=at, fill_after=fill_after_for(sym.currency, at),
        reason=reason)
    s.add(order)
    s.flush()
    return order
