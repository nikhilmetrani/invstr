"""The day-trading engine for one stock on one 1-minute bar (spec 3.5, 3.5a, 3.6).

`process_bar` runs, in order: fill due orders, check stops and targets of open positions, then
on the last bar before the close cancel unfilled orders and (if it applies) sell at the close.
Every fill and cancel is logged as a plain-words event. Only flushes; the caller commits.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import DaySettings, account_settings
from invstr.calendar import TORONTO
from invstr.day.data import MinuteBar, local_date
from invstr.day.events import log
from invstr.day.orders import DEFAULT_OR_MINUTES, FALLBACK_STOP_PCT, stop_from_spec
from invstr.day.rules import level_value
from invstr.fees import FxFee, fx_fee_of
from invstr.models import DayEvent, DayOrder, IntradayBar, Position, Symbol, Trade
from invstr.money import D, cash, px, qty_str
from invstr.paper.cash import book_buy_cash, spendable
from invstr.paper.orders import max_affordable_shares
from invstr.paper.positions import sell_shares
from invstr.paper.valuation import fx_on_or_before
from invstr.sizing import stop_for

NO_CASH = "not enough cash"
NO_RATE = "no USD/CAD rate"
NOT_FILLED_BY_CLOSE = "not filled by the close"
POSITION_CLOSED = "position already closed"
_LEVEL_NAMES = {"or_low": "opening range low", "or_high": "opening range high", "vwap": "VWAP",
                "day_low": "day's low", "day_high": "day's high"}


@dataclass
class _Ctx:
    s: Session
    account_id: int
    sym: Symbol
    bar: MinuteBar
    day: date
    slip: Decimal
    commission: Decimal
    fee: FxFee
    rate: Decimal | None  # USD/CAD on or before the day, None if none stored
    events: list[DayEvent]

    def log(self, kind: str, text: str, strategy_id: int | None = None) -> None:
        self.events.append(log(self.s, at=self.bar.ts, kind=kind, text=text,
                               account_id=self.account_id, strategy_id=strategy_id,
                               symbol_id=self.sym.id))


def _fmt(x: Decimal) -> str:
    """152.18 -> '152.18', 99.0495 -> '99.0495', 152 -> '152.00'."""
    x = px(x)
    return f"{x:.2f}" if x == cash(x) else format(x.normalize(), "f")


def sell_at_close_applies(settings: DaySettings, day: date) -> bool:
    """Whether positions are sold at `day`'s close; a change applies from sell_at_close_from."""
    frm = settings.sell_at_close_from
    if settings.sell_at_close:
        return frm is None or day >= frm
    return frm is not None and day < frm


def _buy_price(c: _Ctx, order: DayOrder) -> Decimal | None:
    open_ = D(str(c.bar.open))
    if order.order_type == "MARKET":
        base = open_
    else:
        limit = order.limit_price
        if D(str(c.bar.low)) > limit:
            return None
        base = min(open_, limit)
    return px(base * (1 + c.slip / 100))


def _sell_price(c: _Ctx, base: Decimal) -> Decimal:
    return px(base * (1 - c.slip / 100))


def _stop_at_fill(c: _Ctx, order: DayOrder, price: Decimal, before, ticker: str) -> Decimal:
    spec = order.stop or {"kind": "PCT", "pct": float(FALLBACK_STOP_PCT)}
    stop = stop_from_spec(spec, price, before)
    if stop is not None:
        return stop
    c.log("INFO", f"{ticker}: {_LEVEL_NAMES[spec['level']]} not usable for the stop, "
                  f"used a 1% stop", order.strategy_id)
    return stop_for(price, FALLBACK_STOP_PCT)


def _target_at_fill(c: _Ctx, order: DayOrder, price: Decimal, stop: Decimal, before,
                    ticker: str) -> Decimal | None:
    spec = order.target or {"kind": "NONE"}
    kind = spec["kind"]
    if kind == "NONE":
        return None
    if kind == "PCT":
        return px(price * (1 + D(spec["pct"]) / 100))
    if kind == "R":
        return px(price + D(spec["r"]) * (price - stop))
    level = (float("nan") if before is None else
             level_value(spec["level"], before, spec.get("or_minutes", DEFAULT_OR_MINUTES)))
    if not math.isnan(level) and px(D(level)) > price:
        return px(D(level))
    c.log("INFO", f"{ticker}: {_LEVEL_NAMES[spec['level']]} not usable for the target, "
                  f"no target", order.strategy_id)
    return None


def _refuse(c: _Ctx, order: DayOrder, note: str, ticker: str) -> None:
    order.status, order.note = "REFUSED", note
    c.log("SKIP", f"{ticker} buy {qty_str(order.shares)} refused: {note}", order.strategy_id)


def _fill_buy(s: Session, c: _Ctx, order: DayOrder, price: Decimal,
              day_df: pd.DataFrame | None) -> None:
    sym, usd = c.sym, c.sym.currency == "USD"
    if usd and c.rate is None:
        return _refuse(c, order, NO_RATE, sym.ticker)
    rate = c.rate if usd else Decimal(1)
    bal = spendable(s, c.day, account_id=c.account_id)
    n = min(order.shares, max_affordable_shares(price, sym.currency, bal, rate, c.fee,
                                                c.commission))
    if n <= 0:
        return _refuse(c, order, NO_CASH, sym.ticker)
    if n < order.shares:
        order.note = f"reduced from {qty_str(order.shares)} shares: {NO_CASH}"
    before = None if day_df is None else day_df[day_df.index < c.bar.ts]
    stop = _stop_at_fill(c, order, price, before, sym.ticker)
    target = _target_at_fill(c, order, price, stop, before, sym.ticker)
    pos = Position(account_id=c.account_id, strategy_id=order.strategy_id, symbol_id=sym.id,
                   shares=n, avg_cost=price, stop_price=stop, target_price=target,
                   opened_on=c.day, opened_at=c.bar.ts, status="OPEN", source="APP",
                   created_by=order.created_by)
    s.add(pos)
    s.flush()
    trade = Trade(position_id=pos.id, side="BUY", shares=n, price=price, currency=sym.currency,
                  fill_date=c.day, reason="SIGNAL" if order.strategy_id else "MANUAL",
                  commission=c.commission, fx_rate=rate, filled_at=c.bar.ts)
    s.add(trade)
    s.flush()
    book_buy_cash(s, account_id=c.account_id, trade_id=trade.id, currency=sym.currency,
                  cost=cash(price * n), commission=c.commission, bal=bal, rate=rate, fee=c.fee,
                  on=c.day)
    order.status, order.filled_at = "FILLED", c.bar.ts
    order.position_id, order.trade_id = pos.id, trade.id
    s.flush()
    text = f"Bought {sym.ticker} {qty_str(n)} @ {_fmt(price)}, stop {_fmt(stop)}"
    if target is not None:
        text += f", target {_fmt(target)}"
    c.log("BUY", text, order.strategy_id)


def _sell(s: Session, c: _Ctx, pos: Position, price: Decimal, reason: str) -> Trade:
    rate = c.rate
    if rate is None:  # no stored rate: keep the buy's
        rate = s.scalar(select(Trade.fx_rate).where(Trade.position_id == pos.id,
                                                    Trade.side == "BUY").limit(1))
    return sell_shares(s, pos, pos.shares, price=price, on=c.day, reason=reason,
                       commission=c.commission, fx_rate=rate, filled_at=c.bar.ts)


def _fill_sell(s: Session, c: _Ctx, order: DayOrder) -> None:
    pos = s.get(Position, order.position_id) if order.position_id else None
    if pos is None or pos.status != "OPEN":
        order.status, order.note = "CANCELLED", POSITION_CLOSED
        c.log("INFO", f"Cancelled {c.sym.ticker} sell: {POSITION_CLOSED}", order.strategy_id)
        return
    trade = _sell(s, c, pos, _sell_price(c, D(str(c.bar.open))), "MANUAL")
    order.status, order.filled_at, order.trade_id = "FILLED", c.bar.ts, trade.id
    c.log("SELL", f"Sold {c.sym.ticker} {qty_str(trade.shares)} @ {_fmt(trade.price)} "
                  f"(sell now)", order.strategy_id)


def _check_exits(s: Session, c: _Ctx, pos: Position) -> None:
    """Stop if the low reaches it (at min(open, stop)), else target if the high reaches it
    (at max(open, target)); both in one bar is the stop. A position bought on this bar is
    checked for its stop only: the bar's order of low and high after the fill is unknown."""
    open_, low, high = D(str(c.bar.open)), D(str(c.bar.low)), D(str(c.bar.high))
    if pos.stop_price is not None and low <= pos.stop_price:
        base, reason, what = min(open_, pos.stop_price), "STOP", "stop hit"
    elif (pos.target_price is not None and pos.opened_at != c.bar.ts
          and high >= pos.target_price):
        base, reason, what = max(open_, pos.target_price), "TARGET", "target hit"
    else:
        return
    trade = _sell(s, c, pos, _sell_price(c, base), reason)
    c.log("SELL", f"{c.sym.ticker} {what}, sold {qty_str(trade.shares)} @ {_fmt(trade.price)}",
          pos.strategy_id)


def _open_positions(s: Session, account_id: int, symbol_id: int) -> list[Position]:
    return list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN").order_by(Position.id)))


def _context(s: Session, account_id: int, sym: Symbol, bar: MinuteBar,
             settings: DaySettings) -> _Ctx:
    day = local_date(bar.ts)
    fx = fx_on_or_before(s, day)
    return _Ctx(s=s, account_id=account_id, sym=sym, bar=bar, day=day,
                slip=settings.slippage_pct,
                commission=cash(account_settings(s, account_id).commission_per_trade),
                fee=fx_fee_of(s, account_id), rate=None if fx is None else fx.rate, events=[])


def process_bar(s: Session, account_id: int, symbol_id: int, bar: MinuteBar, *,
                settings: DaySettings, close_ts: datetime,
                day_df: pd.DataFrame | None = None) -> list[DayEvent]:
    """Apply one 1-minute bar of one stock to an account; returns the events it logged.

    `close_ts` is the stock's market close that day (naive UTC). `day_df` holds that stock's
    session bars up to and including `bar` (for LEVEL stops and targets; levels use only the
    bars before the fill bar). On the last bar before the close it runs `close_session`."""
    sym = s.get(Symbol, symbol_id)
    c = _context(s, account_id, sym, bar, settings)
    due = list(s.scalars(select(DayOrder).where(
        DayOrder.account_id == account_id, DayOrder.symbol_id == symbol_id,
        DayOrder.status == "PENDING", DayOrder.fill_after <= bar.ts).order_by(DayOrder.id)))
    for order in [o for o in due if o.side == "SELL"] + [o for o in due if o.side == "BUY"]:
        if order.side == "SELL":
            _fill_sell(s, c, order)
        elif (price := _buy_price(c, order)) is not None:
            _fill_buy(s, c, order, price, day_df)

    for pos in _open_positions(s, account_id, symbol_id):
        _check_exits(s, c, pos)
    s.flush()
    if bar.ts >= close_ts - timedelta(minutes=1):
        c.events += close_session(s, account_id, symbol_id, close_ts=close_ts, last_bar=bar,
                                  settings=settings)
    return c.events


def close_session(s: Session, account_id: int, symbol_id: int, *, close_ts: datetime,
                  last_bar: MinuteBar | None, settings: DaySettings) -> list[DayEvent]:
    """The stock's close for an account: cancel its orders unfilled by the close and, when
    sell at close applies, sell its OPEN positions at `last_bar`'s close. Without a last bar
    (none near the close), the latest stored bar's close is used, with an INFO note.
    Pending sells of a position sold here are cancelled too. Only flushes."""
    sym = s.get(Symbol, symbol_id)
    final_ts = close_ts - timedelta(minutes=1)
    note = None
    if last_bar is None:
        row = s.scalar(select(IntradayBar).where(
            IntradayBar.symbol_id == symbol_id, IntradayBar.ts < close_ts)
            .order_by(IntradayBar.ts.desc()).limit(1))
        if row is not None:
            last_bar = MinuteBar(final_ts, row.close, row.close, row.close, row.close, 0)
            note = (f"{sym.ticker} had no bar at the close; used its last price "
                    f"{_fmt(D(str(row.close)))} from {_toronto_hhmm(row.ts)}")
    c = _context(s, account_id, sym,
                 last_bar or MinuteBar(final_ts, 0.0, 0.0, 0.0, 0.0, 0), settings)
    for order in s.scalars(select(DayOrder).where(
            DayOrder.account_id == account_id, DayOrder.symbol_id == symbol_id,
            DayOrder.status == "PENDING", DayOrder.fill_after <= close_ts)
            .order_by(DayOrder.id)):
        order.status, order.note = "CANCELLED", NOT_FILLED_BY_CLOSE
        c.log("INFO", f"Cancelled {sym.ticker} {order.side.lower()} "
                      f"{qty_str(order.shares)}: {NOT_FILLED_BY_CLOSE}", order.strategy_id)
    positions = _open_positions(s, account_id, symbol_id)
    if not (positions and sell_at_close_applies(settings, local_date(final_ts))):
        s.flush()
        return c.events
    if last_bar is None:
        c.log("INFO", f"{sym.ticker} has no price; not sold at the close")
        s.flush()
        return c.events
    if note:
        c.log("INFO", note)
    for pos in positions:
        trade = _sell(s, c, pos, _sell_price(c, D(str(last_bar.close))), "CLOSE")
        c.log("SELL", f"{sym.ticker} sold at the close, {qty_str(trade.shares)} @ "
                      f"{_fmt(trade.price)}", pos.strategy_id)
        for order in s.scalars(select(DayOrder).where(
                DayOrder.account_id == account_id, DayOrder.position_id == pos.id,
                DayOrder.side == "SELL", DayOrder.status == "PENDING")):
            order.status, order.note = "CANCELLED", "position sold at the close"
            c.log("INFO", f"Cancelled {sym.ticker} sell {qty_str(order.shares)}: "
                          f"position sold at the close", order.strategy_id)
    s.flush()
    return c.events


def _toronto_hhmm(ts: datetime) -> str:
    return ts.replace(tzinfo=UTC).astimezone(TORONTO).strftime("%H:%M")
