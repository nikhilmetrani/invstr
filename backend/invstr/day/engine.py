"""The day-trading engine for one stock on one 1-minute bar (spec 3.5, 3.5a, 3.6).

`process_bar` runs, in order: fill due orders, check stops and targets of open positions,
margin-check open shorts, then on the last bar before the close cancel unfilled orders, (if it
applies) sell and cover at the close, and charge the borrow fee of shorts held overnight.
Every fill and cancel is logged as a plain-words event. Only flushes; the caller commits.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr import direction
from invstr.accounts import (
    DaySettings,
    account_settings,
    account_strategy_ids,
    day_settings,
    get_account,
)
from invstr.calendar import TORONTO
from invstr.day.data import MinuteBar, local_date, resample
from invstr.day.events import log
from invstr.day.limits import LossUnknown, daily_loss, day_bounds
from invstr.day.orders import (
    DEFAULT_OR_MINUTES,
    FALLBACK_STOP_PCT,
    BracketRequest,
    buy_fill_price,
    place_bracket,
    sell_now,
    short_fill_price,
    stop_from_spec,
    target_from_spec,
)
from invstr.day.rules import DayStrategyDef, buy_signal, level_value, sell_signal, strength
from invstr.day.scan import MARKET_CURRENCY
from invstr.fees import FxFee, fx_fee_of
from invstr.models import (
    CashEntry,
    DayEvent,
    DayOrder,
    IntradayBar,
    Position,
    Strategy,
    Symbol,
    Trade,
)
from invstr.money import D, cash, px, qty, qty_str, whole
from invstr.paper import borrow
from invstr.paper.cash import book_buy_cash, book_short_cash, spendable
from invstr.paper.orders import SHORT_CAP, max_affordable_shares, max_short_shares
from invstr.paper.positions import sell_shares
from invstr.paper.valuation import account_value, fx_on_or_before
from invstr.sizing import stop_for

NO_CASH = "not enough cash"
NO_RATE = "no USD/CAD rate"
NOT_FILLED_BY_CLOSE = "not filled by the close"
POSITION_CLOSED = "position already closed"
LOSS_LIMIT = "daily loss limit reached"
_SELL_WHY = {"MANUAL": "sell now", "RULE": "sell rule", "LIMIT": "daily loss limit",
             "MARGIN_CALL": "margin call"}
_COVER_WHY = _SELL_WHY | {"MANUAL": "cover now"}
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


def _entry_price(c: _Ctx, order: DayOrder) -> Decimal | None:
    """A due BUY or SHORT's fill price on this bar, None when its limit isn't reached: a limit
    buy fills when the low reaches it (at min(open, limit)), a limit short when the high does
    (at max(open, limit)); slippage against the order either way."""
    open_ = D(str(c.bar.open))
    short = order.side == "SHORT"
    if order.order_type == "MARKET":
        base = open_
    elif short:
        if D(str(c.bar.high)) < order.limit_price:
            return None
        base = max(open_, order.limit_price)
    else:
        if D(str(c.bar.low)) > order.limit_price:
            return None
        base = min(open_, order.limit_price)
    return (short_fill_price if short else buy_fill_price)(base, c.slip)


def _sell_price(c: _Ctx, base: Decimal) -> Decimal:
    return px(base * (1 - c.slip / 100))


def _close_price(c: _Ctx, pos: Position, base: Decimal) -> Decimal:
    """Closing `pos` at `base`: a long sells under it, a short covers over it (slippage)."""
    if pos.direction == direction.SHORT:
        return buy_fill_price(base, c.slip)
    return _sell_price(c, base)


def _closed_word(pos: Position) -> str:
    return "covered" if pos.direction == direction.SHORT else "sold"


def _stop_at_fill(c: _Ctx, order: DayOrder, price: Decimal, before, ticker: str) -> Decimal:
    dirn = direction.DIRECTION_OF[order.side]
    spec = order.stop or {"kind": "PCT", "pct": float(FALLBACK_STOP_PCT)}
    stop = stop_from_spec(spec, price, before, dirn)
    if stop is not None:
        return stop
    what = (f"the stop price {spec['price']}" if spec["kind"] == "PRICE"
            else _LEVEL_NAMES[spec["level"]])
    c.log("INFO", f"{ticker}: {what} not usable for the stop, used a 1% stop", order.strategy_id)
    return stop_for(price, FALLBACK_STOP_PCT, dirn)


def _target_at_fill(c: _Ctx, order: DayOrder, price: Decimal, stop: Decimal, before,
                    ticker: str) -> Decimal | None:
    dirn = direction.DIRECTION_OF[order.side]
    short = dirn == direction.SHORT
    spec = order.target or {"kind": "NONE"}
    kind = spec["kind"]
    if kind == "NONE":
        return None
    if kind in ("PCT", "R"):
        return target_from_spec(spec, price, stop, dirn)
    if kind == "PRICE":
        target = target_from_spec(spec, price, stop, dirn)
        if target is None:
            c.log("INFO", f"{ticker}: the target price {spec['price']} is not "
                          f"{'below' if short else 'above'} the fill, no target",
                  order.strategy_id)
        return target
    level = (float("nan") if before is None else
             level_value(spec["level"], before, spec.get("or_minutes", DEFAULT_OR_MINUTES)))
    if not math.isnan(level) and (px(D(level)) < price if short else px(D(level)) > price):
        return px(D(level))
    c.log("INFO", f"{ticker}: {_LEVEL_NAMES[spec['level']]} not usable for the target, "
                  f"no target", order.strategy_id)
    return None


def _refuse(c: _Ctx, order: DayOrder, note: str, ticker: str) -> None:
    order.status, order.note = "REFUSED", note
    c.log("SKIP", f"{ticker} {order.side.lower()} {qty_str(order.shares)} refused: {note}",
          order.strategy_id)


def _fill_buy(s: Session, c: _Ctx, order: DayOrder, price: Decimal,
              day_df: pd.DataFrame | None) -> None:
    sym, usd = c.sym, c.sym.currency == "USD"
    if usd and c.rate is None:
        return _refuse(c, order, NO_RATE, sym.ticker)
    rate = c.rate if usd else Decimal(1)
    bal = spendable(s, c.day, account_id=c.account_id)
    n = min(order.shares, max_affordable_shares(price, sym.currency, bal, rate, c.fee,
                                                c.commission,
                                                whole_shares=order.shares == whole(order.shares)))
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


def _short_cap_shares(s: Session, c: _Ctx, price: Decimal, rate: Decimal,
                      max_short_pct: Decimal | None, whole_shares: bool) -> Decimal:
    """Shares the account's short cap leaves room for now (no cap: unlimited)."""
    if max_short_pct is None:
        return Decimal("Infinity")
    value = account_value(s, c.day, fx_on_or_before(s, c.day), account_id=c.account_id)
    room = max_short_pct * value.total_cad / 100 - abs(value.short_cad)
    if room <= 0:
        return Decimal(0)
    n = qty(room / (price * rate))
    return whole(n) if whole_shares else n


def _fill_short(s: Session, c: _Ctx, order: DayOrder, price: Decimal,
                day_df: pd.DataFrame | None) -> None:
    """Fill a SHORT as a new position (never merged): proceeds in, its margin locked as
    collateral, cut to the cash for the margin and to the account's short cap."""
    sym, usd = c.sym, c.sym.currency == "USD"
    if usd and c.rate is None:
        return _refuse(c, order, NO_RATE, sym.ticker)
    rate = c.rate if usd else Decimal(1)
    acc = account_settings(s, c.account_id)
    whole_shares = order.shares == whole(order.shares)
    bal = spendable(s, c.day, account_id=c.account_id)
    by_cash = max_short_shares(price, sym.currency, bal, rate, c.fee, c.commission,
                               acc.short_margin_pct, whole_shares=whole_shares)
    by_cap = _short_cap_shares(s, c, price, rate, acc.max_short_pct, whole_shares)
    n = min(order.shares, by_cash, by_cap)
    if n <= 0:
        return _refuse(c, order, SHORT_CAP if by_cap <= 0 else NO_CASH, sym.ticker)
    if n < order.shares:
        why = SHORT_CAP if by_cap < by_cash else NO_CASH
        order.note = f"reduced from {qty_str(order.shares)} shares: {why}"
    before = None if day_df is None else day_df[day_df.index < c.bar.ts]
    stop = _stop_at_fill(c, order, price, before, sym.ticker)
    target = _target_at_fill(c, order, price, stop, before, sym.ticker)
    pos = Position(account_id=c.account_id, strategy_id=order.strategy_id, symbol_id=sym.id,
                   shares=n, avg_cost=price, stop_price=stop, target_price=target,
                   opened_on=c.day, opened_at=c.bar.ts, status="OPEN", source="APP",
                   created_by=order.created_by, direction=direction.SHORT,
                   collateral=Decimal("0.00"))
    s.add(pos)
    s.flush()
    trade = Trade(position_id=pos.id, side="SHORT", shares=n, price=price,
                  currency=sym.currency, fill_date=c.day,
                  reason="SIGNAL" if order.strategy_id else "MANUAL",
                  commission=c.commission, fx_rate=rate, filled_at=c.bar.ts)
    s.add(trade)
    s.flush()
    proceeds = cash(price * n)
    margin = direction.short_margin(price, n, acc.short_margin_pct)
    book_short_cash(s, account_id=c.account_id, trade_id=trade.id, position_id=pos.id,
                    currency=sym.currency, proceeds=proceeds, margin=margin,
                    commission=c.commission, bal=bal, rate=rate, fee=c.fee, on=c.day)
    # Locked only now: the margin conversion above must not see it locked.
    pos.collateral = cash(proceeds + margin)
    order.status, order.filled_at = "FILLED", c.bar.ts
    order.position_id, order.trade_id = pos.id, trade.id
    s.flush()
    text = f"Shorted {sym.ticker} {qty_str(n)} @ {_fmt(price)}, stop {_fmt(stop)}"
    if target is not None:
        text += f", target {_fmt(target)}"
    c.log("SHORT", text, order.strategy_id)


def _sell(s: Session, c: _Ctx, pos: Position, price: Decimal, reason: str) -> Trade:
    rate = c.rate
    if rate is None:  # no stored rate: keep the opening trade's
        rate = s.scalar(select(Trade.fx_rate).where(
            Trade.position_id == pos.id,
            Trade.side == direction.OPEN_SIDE[pos.direction]).limit(1))
    return sell_shares(s, pos, pos.shares, price=price, on=c.day, reason=reason,
                       commission=c.commission, fx_rate=rate, filled_at=c.bar.ts)


def _close_kind(pos: Position) -> str:
    """The event kind of closing `pos`: SELL for a long, COVER for a short."""
    return direction.CLOSE_SIDE[pos.direction]


def _fill_sell(s: Session, c: _Ctx, order: DayOrder) -> None:
    """Fill a due SELL or COVER of a whole position at the bar's open (with slippage)."""
    pos = s.get(Position, order.position_id) if order.position_id else None
    if pos is None or pos.status != "OPEN":
        order.status, order.note = "CANCELLED", POSITION_CLOSED
        c.log("INFO", f"Cancelled {c.sym.ticker} {order.side.lower()}: {POSITION_CLOSED}",
              order.strategy_id)
        return
    reason = order.reason or "MANUAL"
    trade = _sell(s, c, pos, _close_price(c, pos, D(str(c.bar.open))), reason)
    order.status, order.filled_at, order.trade_id = "FILLED", c.bar.ts, trade.id
    why = (_COVER_WHY if pos.direction == direction.SHORT else _SELL_WHY)[reason]
    c.log(_close_kind(pos), f"{_closed_word(pos).capitalize()} {c.sym.ticker} "
                            f"{qty_str(trade.shares)} @ {_fmt(trade.price)} ({why})",
          order.strategy_id)


def _check_exits(s: Session, c: _Ctx, pos: Position) -> None:
    """Stop if the bar reaches it (a long's low, a short's high; filled at the stop or a worse
    open), else the target (a long's high, a short's low; at the target or a better open);
    both in one bar is the stop. A position opened on this bar is checked for its stop only:
    the bar's order of low and high after the fill is unknown."""
    open_, low, high = D(str(c.bar.open)), D(str(c.bar.low)), D(str(c.bar.high))
    dirn = pos.direction
    if pos.stop_price is not None and direction.stop_hit(dirn, low, high, pos.stop_price):
        base, reason, what = direction.stop_fill(dirn, open_, pos.stop_price), "STOP", "stop hit"
    elif (pos.target_price is not None and pos.opened_at != c.bar.ts
          and direction.target_hit(dirn, low, high, pos.target_price)):
        base, reason, what = (direction.target_fill(dirn, open_, pos.target_price), "TARGET",
                              "target hit")
    else:
        return
    trade = _sell(s, c, pos, _close_price(c, pos, base), reason)
    c.log(_close_kind(pos), f"{c.sym.ticker} {what}, {_closed_word(pos)} "
                            f"{qty_str(trade.shares)} @ {_fmt(trade.price)}", pos.strategy_id)


def _margin_check(s: Session, c: _Ctx, pos: Position) -> None:
    """A short whose buy-back at the bar's close reaches its collateral: cover it at the next
    minute (MARGIN_CALL), unless a cover is already pending."""
    if (pos.direction != direction.SHORT or pos.status != "OPEN"
            or D(str(c.bar.close)) * pos.shares < (pos.collateral or 0)
            or _pending_close(s, pos.id)):
        return
    sell_now(s, c.account_id, pos.id, at=c.bar.ts, reason="MARGIN_CALL")
    c.log("INFO", f"Margin call: {c.sym.ticker} covers at the next minute", pos.strategy_id)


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
    closing = [o for o in due if o.side in direction.CLOSING_SIDES]
    for order in closing + [o for o in due if o.side in direction.OPENING_SIDES]:
        if order.side in direction.CLOSING_SIDES:
            _fill_sell(s, c, order)
        elif (price := _entry_price(c, order)) is not None:
            (_fill_short if order.side == "SHORT" else _fill_buy)(s, c, order, price, day_df)

    for pos in _open_positions(s, account_id, symbol_id):
        _check_exits(s, c, pos)
    for pos in _open_positions(s, account_id, symbol_id):
        _margin_check(s, c, pos)
    s.flush()
    if bar.ts >= close_ts - timedelta(minutes=1):
        c.events += close_session(s, account_id, symbol_id, close_ts=close_ts, last_bar=bar,
                                  settings=settings)
    return c.events


def close_session(s: Session, account_id: int, symbol_id: int, *, close_ts: datetime,
                  last_bar: MinuteBar | None, settings: DaySettings) -> list[DayEvent]:
    """The stock's close for an account: cancel its orders unfilled by the close and, when
    sell at close applies, sell (cover) its OPEN longs (shorts) at `last_bar`'s close. Without
    a last bar (none near the close), the latest stored bar of that session day is used, with
    an INFO note (its time; it is always from the close's own session day, so live and replay
    notes read the same); with none, the position stays open.
    Pending sells and covers of a position closed here are cancelled too. Shorts still OPEN
    then pay the borrow fee for the nights until the next session, at that close (once a day;
    none without a price). Only flushes."""
    sym = s.get(Symbol, symbol_id)
    final_ts = close_ts - timedelta(minutes=1)
    note = None
    if last_bar is None:
        day = local_date(final_ts)
        row = s.scalar(select(IntradayBar).where(
            IntradayBar.symbol_id == symbol_id, IntradayBar.ts < close_ts,
            IntradayBar.ts >= day_bounds(day)[0])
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
    if positions and sell_at_close_applies(settings, local_date(final_ts)):
        if last_bar is None:
            c.log("INFO", f"{sym.ticker} has no price today; not sold at the close")
        else:
            if note:
                c.log("INFO", note)
            for pos in positions:
                _close_at_close(s, c, pos, D(str(last_bar.close)))
    if last_bar is not None:
        _charge_borrow(s, c, D(str(last_bar.close)))
    s.flush()
    return c.events


def _close_at_close(s: Session, c: _Ctx, pos: Position, close: Decimal) -> None:
    word = _closed_word(pos)
    trade = _sell(s, c, pos, _close_price(c, pos, close), "CLOSE")
    c.log(_close_kind(pos), f"{c.sym.ticker} {word} at the close, {qty_str(trade.shares)} @ "
                            f"{_fmt(trade.price)}", pos.strategy_id)
    for order in s.scalars(select(DayOrder).where(
            DayOrder.account_id == c.account_id, DayOrder.position_id == pos.id,
            DayOrder.side.in_(direction.CLOSING_SIDES), DayOrder.status == "PENDING")):
        order.status, order.note = "CANCELLED", f"position {word} at the close"
        c.log("INFO", f"Cancelled {c.sym.ticker} {order.side.lower()} "
                      f"{qty_str(order.shares)}: position {word} at the close", order.strategy_id)


def _charge_borrow(s: Session, c: _Ctx, close: Decimal) -> None:
    """The borrow fee of each short of the stock still OPEN after the close, once a day."""
    fee_pct = None
    for pos in _open_positions(s, c.account_id, c.sym.id):
        if pos.direction != direction.SHORT or s.scalar(select(CashEntry.id).where(
                CashEntry.account_id == c.account_id, CashEntry.position_id == pos.id,
                CashEntry.kind == "BORROW_FEE", CashEntry.date == c.day).limit(1)) is not None:
            continue
        if fee_pct is None:
            fee_pct = account_settings(s, c.account_id).borrow_fee_pct
        borrow.charge(s, pos, on=c.day, price=px(close), fee_pct=fee_pct)


def _toronto_hhmm(ts: datetime) -> str:
    return ts.replace(tzinfo=UTC).astimezone(TORONTO).strftime("%H:%M")


@dataclass
class MinuteContext:
    """Everything `run_minute` reads besides the ledger, built by the live loop or a replay so
    the engine fetches no data. Frames are 1-minute bars indexed by naive-UTC ts."""

    day_frames: dict[int, pd.DataFrame]  # symbol id -> the session's bars up to the minute
    history: dict[int, pd.DataFrame]  # symbol id -> previous sessions (relative volume)
    prev_close: dict[int, float]  # symbol id -> previous session's close (gap %)
    stocks: dict[int, set[int]]  # account id -> stocks its strategies may buy now
    close_ts: dict[int, datetime]  # symbol id -> that day's session close
    symbols: dict[int, Symbol] = field(default_factory=dict)
    # account id -> stocks its SHORT strategies may short now; None: the same as `stocks`
    short_stocks: dict[int, set[int]] | None = None

    def stocks_for(self, account_id: int, dirn: str) -> set[int]:
        """The stocks the account's strategies of direction `dirn` may enter now."""
        if dirn == direction.SHORT and self.short_stocks is not None:
            return self.short_stocks.get(account_id, set())
        return self.stocks.get(account_id, set())


@dataclass(frozen=True)
class _Candidate:
    strength: float
    strategy: Strategy
    defn: DayStrategyDef
    symbol_id: int

    def key(self):
        return (-self.strength, self.strategy.id, self.symbol_id)


def _strategy_frame(defn: DayStrategyDef, df: pd.DataFrame | None,
                    minute: datetime) -> pd.DataFrame | None:
    """The frame the strategy evaluates on at `minute`: the 1-minute bars, or for a 5-minute
    strategy the 5-minute bars, only when `minute` completes one (else None)."""
    if df is None or df.empty:
        return None
    if defn.bar_minutes == 1:
        return df
    h, m = map(int, _toronto_hhmm(minute).split(":"))
    if (h * 60 + m - (9 * 60 + 30) + 1) % defn.bar_minutes:
        return None
    return resample(df, defn.bar_minutes)


def _history(defn: DayStrategyDef, df: pd.DataFrame | None) -> pd.DataFrame | None:
    if df is None or df.empty or defn.bar_minutes == 1:
        return df
    return resample(df, defn.bar_minutes)


def _bought_today(s: Session, account_id: int, strategy_id: int, symbol_id: int,
                  day: date) -> bool:
    start, end = day_bounds(day)
    return s.scalar(select(DayOrder.id).where(
        DayOrder.account_id == account_id, DayOrder.strategy_id == strategy_id,
        DayOrder.symbol_id == symbol_id, DayOrder.side.in_(direction.OPENING_SIDES),
        DayOrder.status.in_(("PENDING", "FILLED")),
        DayOrder.fill_after >= start, DayOrder.fill_after < end).limit(1)) is not None


_NUMBERS = re.compile(r"[\d.,]+")


def _skip(s: Session, account_id: int, cand: _Candidate, ticker: str, reason: str,
          minute: datetime) -> DayEvent | None:
    """Log "Skipped <ticker>: <reason>" unless the same skip (numbers aside) was logged for
    this strategy and stock today: a signal that holds for an hour is noted once."""
    text = f"Skipped {ticker}: {reason}"
    start, end = day_bounds(local_date(minute))
    key = _NUMBERS.sub("#", text)
    for earlier in s.scalars(select(DayEvent.text).where(
            DayEvent.account_id == account_id, DayEvent.kind == "SKIP",
            DayEvent.strategy_id == cand.strategy.id, DayEvent.symbol_id == cand.symbol_id,
            DayEvent.ts >= start, DayEvent.ts < end)):
        if _NUMBERS.sub("#", earlier) == key:
            return None
    return log(s, at=minute, kind="SKIP", text=text, account_id=account_id,
               strategy_id=cand.strategy.id, symbol_id=cand.symbol_id)


def _pending_close(s: Session, position_id: int) -> bool:
    """Whether the position has a PENDING sell or cover."""
    return s.scalar(select(DayOrder.id).where(
        DayOrder.position_id == position_id, DayOrder.side.in_(direction.CLOSING_SIDES),
        DayOrder.status == "PENDING").limit(1)) is not None


def _check_loss_limit(s: Session, account_id: int, minute: datetime,
                      settings: DaySettings) -> tuple[bool, list[DayEvent]]:
    """Whether buys are blocked: the daily loss limit is reached, or it can't be computed (no
    USD/CAD rate; one DATA event a day). The first time the limit is reached today: one LIMIT
    event, today's PENDING buys and shorts cancelled and (with also_sell_on_loss_limit) a sell
    of every OPEN long and a cover of every OPEN short."""
    day = local_date(minute)
    start, end = day_bounds(day)

    def logged_today(kind: str, text: str | None = None) -> bool:
        q = select(DayEvent.id).where(DayEvent.account_id == account_id, DayEvent.kind == kind,
                                      DayEvent.ts >= start, DayEvent.ts < end)
        if text is not None:
            q = q.where(DayEvent.text == text)
        return s.scalar(q.limit(1)) is not None

    try:
        loss = daily_loss(s, account_id, day=day, at=minute, settings=settings)
    except LossUnknown as e:
        reason = str(e)
        text = f"{reason[0].upper()}{reason[1:]}: the daily loss can't be checked, no new buys"
        if logged_today("DATA", text):
            return True, []
        return True, [log(s, at=minute, kind="DATA", text=text, account_id=account_id)]
    if not loss.reached:
        return False, []
    if logged_today("LIMIT"):
        return True, []
    text = loss.text()
    text = f"{text[0].upper()}{text[1:]}: no new buys today"
    if settings.also_sell_on_loss_limit:
        text += "; selling everything"
    events = [log(s, at=minute, kind="LIMIT", text=text, account_id=account_id)]
    for order in s.scalars(select(DayOrder).where(
            DayOrder.account_id == account_id, DayOrder.side.in_(direction.OPENING_SIDES),
            DayOrder.status == "PENDING", DayOrder.fill_after < end).order_by(DayOrder.id)):
        order.status, order.note = "CANCELLED", LOSS_LIMIT
        ticker = s.get(Symbol, order.symbol_id).ticker
        events.append(log(s, at=minute, kind="INFO", account_id=account_id,
                          strategy_id=order.strategy_id, symbol_id=order.symbol_id,
                          text=f"Cancelled {ticker} {order.side.lower()} "
                               f"{qty_str(order.shares)}: {LOSS_LIMIT}"))
    if settings.also_sell_on_loss_limit:
        for pos in s.scalars(select(Position).where(
                Position.account_id == account_id, Position.status == "OPEN")
                .order_by(Position.id)):
            if not _pending_close(s, pos.id):
                sell_now(s, account_id, pos.id, at=minute, reason="LIMIT")
    return True, events


def _strategy_def(st: Strategy) -> DayStrategyDef:
    return DayStrategyDef.model_validate(st.definition)


def _sell_rules(s: Session, account_id: int, minute: datetime, bars: dict[int, MinuteBar],
                context: MinuteContext) -> None:
    """A strategy's `sell_any` true on its OPEN position (paused or not) -> sell now (RULE); a
    SHORT strategy's short is covered."""
    rows = s.execute(select(Position, Strategy).join(Strategy, Strategy.id == Position.strategy_id)
                     .where(Position.account_id == account_id, Position.status == "OPEN",
                            Strategy.kind == "DAY").order_by(Position.id)).all()
    for pos, st in rows:
        defn = _strategy_def(st)
        if not defn.sell_any or pos.symbol_id not in bars or _pending_close(s, pos.id):
            continue
        sid = pos.symbol_id
        frame = _strategy_frame(defn, context.day_frames.get(sid), minute)
        if frame is not None and sell_signal(defn, frame, _history(defn, context.history.get(sid)),
                                             context.prev_close.get(sid)):
            sell_now(s, account_id, pos.id, at=minute, reason="RULE")


def _buy_candidates(s: Session, account_id: int, minute: datetime, bars: dict[int, MinuteBar],
                    watch: list[int], context: MinuteContext,
                    buy_symbols: set[int] | None, kind: str) -> list[_Candidate]:
    ids = account_strategy_ids(s, account_id)
    if not ids:
        return []
    day, now = local_date(minute), _toronto_hhmm(minute)
    q = select(Strategy).where(Strategy.id.in_(ids), Strategy.kind == "DAY")
    if kind != "REPLAY":  # a replay runs the strategy it was given
        q = q.where(Strategy.active.is_(True), Strategy.archived.is_(False))
    out = []
    for st in s.scalars(q.order_by(Strategy.id)):
        defn = _strategy_def(st)
        if not defn.entry_from <= now <= defn.entry_until:
            continue
        ccys = {MARKET_CURRENCY[m] for m in defn.markets}
        listed = {sid for sid in context.stocks_for(account_id, defn.direction) if sid in bars
                  and (context.symbols.get(sid) or s.get(Symbol, sid)).currency in ccys}
        for sid in watch:
            close = context.close_ts.get(sid)
            if (sid not in listed or sid not in bars or close is None
                    or (buy_symbols is not None and sid not in buy_symbols)
                    or minute >= close - timedelta(minutes=1)
                    or _bought_today(s, account_id, st.id, sid, day)):
                continue
            frame = _strategy_frame(defn, context.day_frames.get(sid), minute)
            if frame is None:
                continue
            hist, prev = _history(defn, context.history.get(sid)), context.prev_close.get(sid)
            if buy_signal(defn, frame, hist, prev):
                out.append(_Candidate(strength(defn, frame, hist, prev), st, defn, sid))
    return sorted(out, key=_Candidate.key)


def run_minute(s: Session, account_id: int, *, minute: datetime, bars: dict[int, MinuteBar],
               watch: list[int], context: MinuteContext,
               buy_symbols: set[int] | None = None) -> list[DayEvent]:
    """One minute for a day account (spec 3.6): settle each stock with a bar (`process_bar`),
    check the daily loss limit, then with auto trading on: strategies' sell rules (covers for
    shorts), and buy signals (shorts for SHORT strategies) strongest first (ties by strategy id, then symbol id), each placed as a
    risk-sized bracket or logged as a SKIP with the limit it would break. `buy_symbols`
    limits the stocks buys are evaluated on (None: all; the live loop leaves out stocks whose
    minute is backlog). Bars must already be stored (prices for sizing and limits are read
    from the ledger). Only flushes."""
    settings = day_settings(s, account_id)
    events: list[DayEvent] = []
    for sid in sorted(bars):
        events += process_bar(s, account_id, sid, bars[sid], settings=settings,
                              close_ts=context.close_ts[sid],
                              day_df=context.day_frames.get(sid))
    limit_reached, limit_events = _check_loss_limit(s, account_id, minute, settings)
    events += limit_events
    account = get_account(s, account_id)
    if not account.auto_trade:
        return events
    _sell_rules(s, account_id, minute, bars, context)
    if limit_reached:
        return events
    for cand in _buy_candidates(s, account_id, minute, bars, watch, context, buy_symbols,
                                account.kind):
        sym = context.symbols.get(cand.symbol_id) or s.get(Symbol, cand.symbol_id)
        req = BracketRequest(symbol_id=cand.symbol_id, shares=None, risk_sized=True,
                             order_type="MARKET", limit_price=None, stop=cand.defn.stop,
                             target=cand.defn.target, strategy_id=cand.strategy.id,
                             side=direction.OPEN_SIDE[cand.defn.direction])
        try:
            place_bracket(s, account_id, req, at=minute)
        except ValueError as e:
            if (event := _skip(s, account_id, cand, sym.ticker, str(e), minute)) is not None:
                events.append(event)
    s.flush()
    return events
