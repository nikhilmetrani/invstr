"""Day-trading orders: bracket buys and shorts (stop and target attached), sell or cover now,
cancel.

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

from invstr import direction
from invstr.accounts import DaySettings, account_settings, day_settings, get_account
from invstr.calendar import next_session_day, session_close_ts, session_open_ts
from invstr.day.data import load_minutes, local_date
from invstr.day.events import log
from invstr.day.limits import NO_RATE, check_limits, est_cost_cad, latest_price, max_size_shares
from invstr.day.rules import StopSpec, TargetSpec, level_value
from invstr.models import DayOrder, Position, Strategy, Symbol
from invstr.money import D, cash, is_qty, px, qty_str
from invstr.paper.orders import COVER_FIRST, SELL_FIRST, SHORTING_OFF
from invstr.paper.valuation import account_value, fx_on_or_before, short_room_cad
from invstr.sizing import SizingInput, size_position, stop_for

FALLBACK_STOP_PCT = Decimal(1)
EXIT_REASONS = ("MANUAL", "RULE", "LIMIT", "MARGIN_CALL")
DEFAULT_OR_MINUTES = 5


@dataclass(frozen=True)
class BracketRequest:
    """A bracket buy or short ticket. shares None means: size from the account's risk per
    trade."""

    symbol_id: int
    shares: Decimal | None
    risk_sized: bool
    order_type: Literal["MARKET", "LIMIT"]
    limit_price: Decimal | None
    stop: StopSpec
    target: TargetSpec
    strategy_id: int | None = None
    note: str = ""
    side: Literal["BUY", "SHORT"] = "BUY"

    def __post_init__(self):
        if self.side not in direction.OPENING_SIDES:
            raise ValueError("side must be BUY or SHORT")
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
              est_cost_cad: Decimal, settings: DaySettings,
              cash_need_cad: Decimal | None = None) -> str | None:
    """The first account limit a buy or short placed at `at` would break, in plain words, or
    None. Checks in order: no buys after, daily loss, trades per day, open positions, size per
    position, cash (`cash_need_cad`, a short's margin, else `est_cost_cad`). Per-day limits
    count the order on its fill_after session date."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError(f"symbol {symbol_id} not found")
    day = local_date(fill_after_for(sym.currency, at))
    return check_limits(s, account_id, at=at, day=day, sym=sym, est_cost_cad=est_cost_cad,
                        settings=settings, cash_need_cad=cash_need_cad)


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


def _beyond_stop(stop: Decimal, price: Decimal, dirn: str) -> Decimal | None:
    """`stop` when it is on the losing side of `price` (below for a long, above for a short)."""
    if dirn == direction.SHORT:
        return stop if stop > price else None
    return stop if 0 < stop < price else None


def stop_from_spec(spec: dict, price: Decimal, df: pd.DataFrame | None,
                   dirn: str = direction.LONG) -> Decimal | None:
    """The stop for a fill at `price` from a stored stop spec; a LEVEL is read from `df` (the
    session's bars before the fill), its buffer moving it away from the price. None when the
    level is not usable (no bars, NaN, or not below the price for a long, above for a short):
    the caller falls back to a 1% stop."""
    if spec["kind"] == "PCT":
        return direction.stop_from_pct(price, D(spec["pct"]), dirn)
    if spec["kind"] == "PRICE":
        return _beyond_stop(px(D(spec["price"])), price, dirn)
    if df is None:
        return None
    level = level_value(spec["level"], df, spec.get("or_minutes", DEFAULT_OR_MINUTES))
    if math.isnan(level):
        return None
    buffer = D(spec.get("buffer_pct", 0)) / 100
    return _beyond_stop(px(D(level) * (1 - direction.sign(dirn) * buffer)), price, dirn)


def _estimated_stop(s: Session, spec: StopSpec | DayOrder, sym: Symbol, price: Decimal,
                    at: datetime, fill_after: datetime, or_minutes: int,
                    dirn: str = direction.LONG) -> Decimal:
    open_ = session_open_ts(sym.currency, local_date(fill_after))
    df = load_minutes(s, sym.id, open_, at + timedelta(seconds=1))
    json = spec.stop if isinstance(spec, DayOrder) else _spec_json(spec, or_minutes)
    stop = stop_from_spec(json, price, df, dirn)
    return stop_for(price, FALLBACK_STOP_PCT, dirn) if stop is None else stop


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
    value = account_value(s, day, fx, account_id=account_id)
    total = value.total_cad
    acc = account_settings(s, account_id)
    dirn = direction.DIRECTION_OF[req.side]
    short_room = None
    if dirn == direction.SHORT and (room := short_room_cad(value, acc.max_short_pct)) is not None:
        short_room = max(room, Decimal(0))
    sizing = size_position(SizingInput(
        portfolio_value_cad=total, risk_pct=acc.risk_pct,
        concentration_pct=settings.max_position_pct, stop_pct=FALLBACK_STOP_PCT, price=price,
        fx_to_cad=rate,
        stop_price=_estimated_stop(s, req.stop, sym, price, at, fill_after, or_minutes, dirn),
        direction=dirn, short_room_cad=short_room))
    shares = min(sizing.shares, max_size_shares(
        price, total_cad=total, max_pct=settings.max_position_pct, rate=rate,
        slippage_pct=settings.slippage_pct, commission=cash(acc.commission_per_trade)))
    if shares <= 0:
        verb = "shorts" if dirn == direction.SHORT else "buys"
        raise ValueError(f"the risk per trade {verb} less than 1 share")
    return shares


def _rate(s: Session, sym: Symbol, at: datetime) -> Decimal:
    """USD/CAD for `sym` at `at` (1 for CAD; 0 for a USD stock with no rate: check_buy refuses
    it first)."""
    fx = fx_on_or_before(s, local_date(at))
    return Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else Decimal(0))


def _est_cost_cad(s: Session, account_id: int, sym: Symbol, shares: Decimal, price: Decimal,
                  at: datetime, settings: DaySettings) -> Decimal:
    """The buy's estimated cost in CAD (the position's size for a short)."""
    return est_cost_cad(price, shares, rate=_rate(s, sym, at), slippage_pct=settings.slippage_pct,
                        commission=cash(account_settings(s, account_id).commission_per_trade))


def _est_margin_cad(s: Session, account_id: int, sym: Symbol, shares: Decimal, price: Decimal,
                    at: datetime, settings: DaySettings) -> Decimal:
    """The cash a short locks in CAD: the margin on its estimated proceeds plus commission."""
    acc = account_settings(s, account_id)
    fill = short_fill_price(price, settings.slippage_pct)
    margin = direction.short_margin(fill, shares, acc.short_margin_pct)
    return cash((margin + cash(acc.commission_per_trade)) * _rate(s, sym, at))


def buy_fill_price(base: Decimal, slippage_pct: Decimal) -> Decimal:
    """The price a buy (or a cover) fills at: `base` plus slippage."""
    return px(base * (1 + slippage_pct / 100))


def short_fill_price(base: Decimal, slippage_pct: Decimal) -> Decimal:
    """The price a short fills at: `base` minus slippage."""
    return px(base * (1 - slippage_pct / 100))


def target_from_spec(spec: dict, price: Decimal, stop: Decimal,
                     dirn: str = direction.LONG) -> Decimal | None:
    """The target for a fill at `price` with `stop`, from a PCT, R or PRICE spec (a PRICE not
    beyond the fill, above for a long and below for a short, gives None); None for NONE and for
    a LEVEL (read from the session's bars at the fill)."""
    short = dirn == direction.SHORT
    if spec["kind"] == "PCT":
        return px(price * (1 + direction.sign(dirn) * D(spec["pct"]) / 100))
    if spec["kind"] == "R":
        return px(price + D(spec["r"]) * (price - stop))
    if spec["kind"] == "PRICE":
        target = px(D(spec["price"]))
        return target if (target < price if short else target > price) else None
    return None


@dataclass(frozen=True)
class BracketEstimate:
    shares: Decimal
    est_cost_cad: Decimal  # the position's size for a short
    fill_price: Decimal
    stop: Decimal
    target: Decimal | None
    risk_cad: Decimal
    warnings: list[str]
    est_margin_cad: Decimal | None = None  # a short's margin plus commission; None for a buy


def estimate_bracket(s: Session, order: DayOrder, *, at: datetime) -> BracketEstimate:
    """What a placed bracket order is expected to fill at, with its stop, target and the money
    at risk (CAD). A LEVEL stop or target is estimated from the bars so far (stop) or left
    unset (target) with a warning. For a short the cost is the position's size and
    `est_margin_cad` the cash it locks."""
    sym = s.get(Symbol, order.symbol_id)
    settings = day_settings(s, order.account_id)
    dirn = direction.DIRECTION_OF[order.side]
    short = dirn == direction.SHORT
    price = order.limit_price if order.order_type == "LIMIT" else latest_price(s, sym.id, at)
    fill = (short_fill_price if short else buy_fill_price)(price, settings.slippage_pct)
    stop = _estimated_stop(s, order, sym, fill, at, fill_after_for(sym.currency, at),
                           _or_minutes(s, order.strategy_id), dirn)
    fx = fx_on_or_before(s, local_date(at))
    rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else None)
    if rate is None:  # place_bracket refuses a USD stock with no rate first
        raise ValueError(NO_RATE)
    warnings = []
    if order.target["kind"] == "LEVEL":
        warnings.append("the target is a price level; it is set when the order fills")
    if order.stop["kind"] == "LEVEL":
        warnings.append("the stop is a price level; it is set when the order fills")
    below, above = ("above", "below") if short else ("below", "above")
    if (order.stop["kind"] == "PRICE"
            and _beyond_stop(px(D(order.stop["price"])), fill, dirn) is None):
        warnings.append(f"the stop price is not {below} the expected fill; a 1% stop is used")
    if order.target["kind"] == "PRICE" and target_from_spec(order.target, fill, stop, dirn) is None:
        warnings.append(f"the target price is not {above} the expected fill; there is no target")
    commission = cash(account_settings(s, order.account_id).commission_per_trade)
    return BracketEstimate(
        shares=order.shares, est_cost_cad=cash((fill * order.shares + commission) * rate),
        fill_price=fill, stop=stop, target=target_from_spec(order.target, fill, stop, dirn),
        risk_cad=cash(abs(fill - stop) * order.shares * rate), warnings=warnings,
        est_margin_cad=(_est_margin_cad(s, order.account_id, sym, order.shares, price, at,
                                        settings) if short else None))


def _check_direction(s: Session, account_id: int, symbol_id: int, side: str) -> None:
    """One direction per stock: no short beside a long (open or a pending buy), no buy beside
    a short; and no short while shorting is off."""
    if side == "SHORT" and not account_settings(s, account_id).short_enabled:
        raise ValueError(SHORTING_OFF)
    other = direction.LONG if side == "SHORT" else direction.SHORT
    held = s.scalar(select(Position.id).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN", Position.direction == other).limit(1))
    pending = s.scalar(select(DayOrder.id).where(
        DayOrder.account_id == account_id, DayOrder.symbol_id == symbol_id,
        DayOrder.status == "PENDING", DayOrder.side == direction.OPEN_SIDE[other]).limit(1))
    if held is not None or pending is not None:
        raise ValueError(SELL_FIRST if side == "SHORT" else COVER_FIRST)


def place_bracket(s: Session, account_id: int, req: BracketRequest, *, at: datetime) -> DayOrder:
    """A PENDING bracket buy or short filling on the next bar after `at`. Flushes."""
    acc = get_account(s, account_id)
    if acc.kind not in ("DAY", "REPLAY"):
        raise ValueError("bracket orders are for day-trading accounts only")
    settings = day_settings(s, account_id)
    sym = s.get(Symbol, req.symbol_id)
    if sym is None:
        raise LookupError(f"symbol {req.symbol_id} not found")
    _check_direction(s, account_id, sym.id, req.side)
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
    margin = (_est_margin_cad(s, account_id, sym, shares, price, at, settings)
              if req.side == "SHORT" else None)
    reason = check_buy(s, account_id, at=at, symbol_id=sym.id,
                       est_cost_cad=_est_cost_cad(s, account_id, sym, shares, price, at,
                                                  settings),
                       settings=settings, cash_need_cad=margin)
    if reason:
        raise ValueError(reason)
    order = DayOrder(
        account_id=account_id, strategy_id=req.strategy_id, symbol_id=sym.id, side=req.side,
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
    """A PENDING MARKET order closing the whole position (SELL for a long, COVER for a short),
    filling on the next bar with trade reason `reason`: MANUAL (the owner), RULE (a strategy's
    exit rule), LIMIT (the daily loss limit's "also sell everything") or MARGIN_CALL.
    Flushes."""
    if reason not in EXIT_REASONS:
        raise ValueError(f"unknown exit reason {reason!r}")
    pos = s.get(Position, position_id)
    if pos is None or pos.account_id != account_id:
        raise LookupError(f"position {position_id} not found")
    if pos.status != "OPEN":
        raise ValueError(f"position {position_id} is not open")
    if s.scalar(select(DayOrder.id).where(
            DayOrder.position_id == pos.id, DayOrder.side.in_(direction.CLOSING_SIDES),
            DayOrder.status == "PENDING").limit(1)) is not None:
        what = "cover" if pos.direction == direction.SHORT else "sell"
        raise ValueError(f"position {position_id} already has a pending {what}")
    sym = s.get(Symbol, pos.symbol_id)
    order = DayOrder(
        account_id=account_id, strategy_id=pos.strategy_id, symbol_id=pos.symbol_id,
        side=direction.CLOSE_SIDE[pos.direction], shares=pos.shares, order_type="MARKET",
        position_id=pos.id,
        status="PENDING", placed_at=at, fill_after=fill_after_for(sym.currency, at),
        reason=reason)
    s.add(order)
    s.flush()
    return order
