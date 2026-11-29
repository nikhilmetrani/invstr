"""Paper orders: placing a ticket, cancelling it, and filling it on a later daily bar.

Shares typed on the ticket are the shares ordered; a buy is cut down only when cash is
short, a short when its margin is short or the account's short cap is reached. A market
order fills at the open. A limit buy (or cover) fills when the day's low reaches the limit,
at min(open, limit); a limit sell (or short) when the high reaches it, at max(open, limit).
A DAY limit not reached on a session with a bar expires; a GTC one waits. No bar on the
day (a data gap) always waits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import account_settings, account_strategy_ids, get_account
from invstr.calendar import next_fill_date
from invstr.data.store import FxResult, bar_on
from invstr.data.types import Bar
from invstr.direction import (
    CLOSE_SIDE,
    CLOSING_SIDES,
    DIRECTION_OF,
    LONG,
    OPENING_SIDES,
    SHORT,
    short_margin,
)
from invstr.fees import FxFee, cad_needed_for_usd, fx_fee_of
from invstr.models import Order, Position, Signal, SignalAction, Symbol, Trade
from invstr.money import QTY_STEP, D, cash, is_qty, px, qty, qty_str, whole
from invstr.paper.cash import book_buy_cash, book_short_cash, spendable
from invstr.paper.positions import sell_shares
from invstr.sizing import stop_for

NO_CASH = "not enough cash"
LIMIT_NOT_REACHED = "limit not reached"
STOP_ABOVE_FILL = "stop above fill price ignored"
STOP_BELOW_FILL = "stop below fill price ignored"
SHORT_CAP = "short cap reached"
SHORTING_OFF = "shorting is off for this account"
SELL_FIRST = "Sell your shares first, then short"
COVER_FIRST = "Cover first, then buy"
POSITION_CLOSED = "position already closed"

SIDES = ("BUY", "SELL", "SHORT", "COVER")
ORDER_TYPES = ("MARKET", "LIMIT")
TIFS = ("DAY", "GTC")
STOP_MODES = ("PCT", "PRICE", "NONE")
_ZERO, _HUNDRED = Decimal(0), Decimal(100)


MAX_REASON = 200


class DuplicateOrder(Exception):
    pass


@dataclass
class FillResult:
    order_id: int
    status: str
    shares: Decimal
    price: Decimal | None
    note: str


@dataclass(frozen=True)
class OrderRequest:
    """An order ticket. Checks that need no database run on construction."""

    side: str
    symbol_id: int
    shares: Decimal  # up to 4 decimal places
    order_type: str = "MARKET"
    limit_price: Decimal | None = None
    tif: str = "DAY"
    stop_mode: str = "PCT"  # PCT with no value means the account's stop_pct
    stop_value: Decimal | None = None
    position_id: int | None = None
    signal_id: int | None = None
    plan_step_id: int | None = None  # a READY holding-plan step this BUY carries out
    created_by: str | None = None  # NULL = owner, "claude"
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.side not in SIDES:
            raise ValueError(f"unknown side: {self.side!r}")
        try:
            shares = D(self.shares)  # D(True) is Decimal("True"): an InvalidOperation
        except ArithmeticError:
            raise ValueError("shares must be a number") from None
        if not is_qty(shares) or shares <= 0:
            raise ValueError("shares must be more than 0, with at most 4 decimal places")
        object.__setattr__(self, "shares", shares)
        if self.plan_step_id is not None and self.side != "BUY":
            raise ValueError("plan_step_id is only for BUY orders")
        if self.reason is not None and len(self.reason) > MAX_REASON:
            raise ValueError(f"reason can be at most {MAX_REASON} characters")
        if self.order_type not in ORDER_TYPES:
            raise ValueError(f"unknown order type: {self.order_type!r}")
        if self.order_type == "LIMIT":
            if self.limit_price is None or not D(self.limit_price) > _ZERO:
                raise ValueError("a LIMIT order needs a limit price > 0")
        elif self.limit_price is not None:
            raise ValueError("a MARKET order takes no limit price")
        if self.tif not in TIFS:
            raise ValueError(f"unknown time in force: {self.tif!r}")
        if self.stop_mode not in STOP_MODES:
            raise ValueError(f"unknown stop mode: {self.stop_mode!r}")
        v = self.stop_value
        if self.stop_mode == "PCT" and v is not None and not _ZERO < D(v) < _HUNDRED:
            raise ValueError("a PCT stop must be in (0, 100)")
        if self.stop_mode == "PRICE" and (v is None or not D(v) > _ZERO):
            raise ValueError("a PRICE stop needs a stop price > 0")
        if self.stop_mode == "NONE" and v is not None:
            raise ValueError("stop mode NONE takes no stop value")


# --- placing / cancelling ---------------------------------------------------------------


def _signal_for(s: Session, req: OrderRequest, account_id: int) -> Signal | None:
    if req.signal_id is None:
        return None
    sig = s.get(Signal, req.signal_id)
    if sig is None:
        raise ValueError(f"unknown signal: {req.signal_id}")
    if sig.side != req.side or sig.symbol_id != req.symbol_id:
        raise ValueError("signal does not match the order's side and symbol")
    if req.side in OPENING_SIDES and sig.strategy_id not in account_strategy_ids(s, account_id):
        raise ValueError("the signal's strategy is not assigned to this account")
    if req.side in CLOSING_SIDES and sig.position_id != req.position_id:
        raise ValueError("signal is for a different position")
    return sig


def _position_to_close(s: Session, req: OrderRequest, account_id: int) -> Position:
    """The OPEN position a SELL (long) or COVER (short) closes."""
    pos = s.get(Position, req.position_id) if req.position_id is not None else None
    if pos is None or pos.account_id != account_id or pos.status != "OPEN":
        raise ValueError(f"{req.side} requires a position_id OPEN in this account")
    if pos.symbol_id != req.symbol_id:
        raise ValueError("position does not hold this symbol")
    if pos.direction != DIRECTION_OF[req.side]:
        raise ValueError(f"a {pos.direction.lower()} position closes with "
                         f"{CLOSE_SIDE[pos.direction]}, not {req.side}")
    if req.shares > pos.shares:
        raise ValueError(f"cannot {req.side.lower()} {qty_str(req.shares)} shares: "
                         f"position holds {qty_str(pos.shares)}")
    dup = s.scalar(select(Order.id).where(
        Order.account_id == account_id, Order.position_id == pos.id,
        Order.side == req.side, Order.status == "PENDING"))
    if dup is not None:
        raise DuplicateOrder(f"{req.side.lower()} order {dup} is already pending "
                             f"for this position")
    return pos


def _check_direction(s: Session, req: OrderRequest, account_id: int, short_enabled: bool) -> None:
    """One direction per stock: no short beside a long (open or a pending buy), no buy
    beside a short."""
    if req.side not in OPENING_SIDES:
        return
    if req.side == "SHORT" and not short_enabled:
        raise ValueError(SHORTING_OFF)
    other = LONG if req.side == "SHORT" else SHORT
    held = s.scalar(select(Position.id).where(
        Position.account_id == account_id, Position.symbol_id == req.symbol_id,
        Position.status == "OPEN", Position.direction == other).limit(1))
    pending = s.scalar(select(Order.id).where(
        Order.account_id == account_id, Order.symbol_id == req.symbol_id,
        Order.status == "PENDING", Order.side == ("BUY" if other == LONG else "SHORT")
    ).limit(1))
    if held is not None or pending is not None:
        raise ValueError(SELL_FIRST if req.side == "SHORT" else COVER_FIRST)


def _act_on_signal(s: Session, signal_id: int, account_id: int,
                   position_id: int | None) -> None:
    action = s.get(SignalAction, (signal_id, account_id))
    if action is None:
        s.add(SignalAction(signal_id=signal_id, account_id=account_id, status="ACTED",
                           position_id=position_id))
    else:
        action.status = "ACTED"
        action.position_id = position_id if position_id is not None else action.position_id


def _default_stop_pct(s: Session, sig: Signal | None, account_stop_pct: Decimal) -> Decimal:
    """A buy or short from a signal defaults to its strategy's stop %, any other to the
    account's (`stop_pct`, or `short_stop_pct` for a short)."""
    if sig is None:
        return account_stop_pct
    from invstr.engine.signals import signal_stop_pct  # signals imports this module
    return signal_stop_pct(s, sig)


def _investing_replay_account(s: Session, account_id: int) -> bool:
    from invstr.models import DayReplay
    return s.scalar(select(DayReplay.id).where(
        DayReplay.account_id == account_id, DayReplay.kind == "INVESTING").limit(1)) is not None


def place_order(s: Session, req: OrderRequest, *, account_id: int, now: datetime,
                allow_replay: bool = False) -> Order:
    """Record a PENDING order to fill from the next session's bar. Only flushes.

    Only INVESTING accounts; `allow_replay` (the replay's own trading) also lets in the
    REPLAY account of an investment replay, never a day replay's."""
    kind = get_account(s, account_id).kind
    if kind != "INVESTING" and not (
            allow_replay and kind == "REPLAY" and _investing_replay_account(s, account_id)):
        raise ValueError("day-trading accounts use bracket orders")
    settings = account_settings(s, account_id)
    sym = s.get(Symbol, req.symbol_id)
    if sym is None:
        raise ValueError(f"unknown symbol: {req.symbol_id}")
    _check_direction(s, req, account_id, settings.short_enabled)
    sig = _signal_for(s, req, account_id)
    step = None
    if req.plan_step_id is not None:
        from invstr.paper.plans import step_for_order  # plans imports valuation, not orders
        step = step_for_order(s, req.plan_step_id, account_id=account_id, symbol_id=sym.id)
    if req.side in CLOSING_SIDES:
        pos = _position_to_close(s, req, account_id)
        strategy_id, position_id = pos.strategy_id, pos.id
        stop_mode, stop_value = "NONE", None
    else:
        if req.position_id is not None:
            raise ValueError("position_id is only for SELL and COVER orders")
        strategy_id = sig.strategy_id if sig is not None else None
        position_id = None
        stop_mode, stop_value = req.stop_mode, req.stop_value
        if stop_mode == "PCT" and stop_value is None:
            stop_value = _default_stop_pct(
                s, sig, settings.short_stop_pct if req.side == "SHORT" else settings.stop_pct)
        if stop_value is not None:
            stop_value = D(stop_value)

    order = Order(
        account_id=account_id, side=req.side, symbol_id=sym.id, strategy_id=strategy_id,
        shares=req.shares, order_type=req.order_type,
        limit_price=None if req.limit_price is None else px(req.limit_price),
        tif=req.tif, stop_mode=stop_mode, stop_value=stop_value, position_id=position_id,
        signal_id=req.signal_id, rank_score=sig.rank_score if sig is not None else None,
        fill_on=next_fill_date(now, sym.currency), status="PENDING",
        created_by=req.created_by, reason=req.reason,
    )
    s.add(order)
    if sig is not None:
        _act_on_signal(s, sig.id, account_id, position_id)
    s.flush()
    if step is not None:
        from invstr.paper.plans import mark_ordered
        mark_ordered(s, step, order, now.date())
        s.flush()
    return order


def cancel_order(s: Session, order_id: int, *, account_id: int) -> None:
    """Cancel a PENDING order of the account; its signal becomes actionable again."""
    order = s.get(Order, order_id)
    if order is None or order.account_id != account_id or order.status != "PENDING":
        raise ValueError(f"order {order_id} is not pending in this account")
    order.status = "CANCELLED"
    s.flush()
    if order.signal_id is not None:
        still_used = s.scalar(select(Order.id).where(
            Order.account_id == account_id, Order.signal_id == order.signal_id,
            Order.status.in_(("PENDING", "FILLED"))).limit(1))
        action = s.get(SignalAction, (order.signal_id, account_id))
        if still_used is None and action is not None:
            s.delete(action)
    s.flush()


# --- affordability ------------------------------------------------------------------------


def _fits(n: Decimal, price, currency, bal, rate, fee, commission) -> bool:
    return _need_fits(cash(price * n) + commission, currency, bal, rate, fee)


def _need_fits(need: Decimal, currency, bal, rate, fee) -> bool:
    """Whether cash pays `need` (in the stock's currency), converting CAD for a USD shortfall."""
    if currency == "CAD":
        return bal["CAD"] - need >= 0
    shortfall = need - bal["USD"]
    if shortfall <= 0:
        return True
    return bal["CAD"] - cad_needed_for_usd(shortfall, rate, fee) >= 0


def max_affordable_shares(
    price: Decimal,
    currency: str,
    bal: dict[str, Decimal],
    rate: Decimal,
    fee: FxFee,
    commission: Decimal,
    *,
    whole_shares: bool = False,
) -> Decimal:
    """Most shares (to 4 decimal places, or whole shares) cash can pay for, including commission and any FX
    conversion fee.

    For USD: usable = USD + CAD / (rate x (1 + pct)), or USD + (CAD - fixed) / rate. The
    estimate is then checked with the ledger's exact rounding so neither balance can end
    up negative.
    """
    if price <= 0:
        return Decimal(0)
    commission = cash(commission)
    if currency == "CAD":
        usable = bal["CAD"] - commission
    else:
        if fee.kind == "FIXED":
            usable = bal["USD"] - commission + max(bal["CAD"] - fee.value, Decimal(0)) / rate
        else:
            usable = bal["USD"] - commission + bal["CAD"] / (rate * (1 + fee.value / 100))
    if usable <= 0:
        return Decimal(0)
    # The ledger rounds cost half up, so up to half a cent more than the exact estimate can
    # fit: start just above it, step down until the ledger's rounding agrees (a cent's
    # worth of shares at a time), then back up 0.0001 at a time.
    top = n = qty((usable + Decimal("0.005")) / price)
    step = max(QTY_STEP, qty(Decimal("0.01") / price))
    fits = lambda k: _fits(k, price, currency, bal, rate, fee, commission)
    while n > 0 and not fits(n):
        n = max(Decimal(0), n - step)
    while n + QTY_STEP <= top and fits(n + QTY_STEP):
        n += QTY_STEP
    return whole(n) if whole_shares else n


def max_short_shares(
    price: Decimal,
    currency: str,
    bal: dict[str, Decimal],
    rate: Decimal,
    fee: FxFee,
    commission: Decimal,
    margin_pct: Decimal,
    *,
    whole_shares: bool = False,
) -> Decimal:
    """Most shares a short's extra margin (`short_margin`, as the fill books it, plus
    commission and any FX conversion fee) can be paid for; a margin of 0 means unlimited
    by cash once the commission (and any FX conversion for it) fits."""
    commission = cash(commission)
    if px(price * margin_pct / 100) <= 0:
        fits = _need_fits(commission, currency, bal, rate, fee)
        return Decimal("Infinity") if fits else Decimal(0)
    # Estimate from the unrounded margin a share (within a cent of the booked margin), then
    # settle with the booked margin's rounding.
    n = max_affordable_shares(price * margin_pct / 100, currency, bal, rate, fee, commission)
    fits = lambda k: _need_fits(short_margin(price, k, margin_pct) + commission,
                                currency, bal, rate, fee)
    while n > 0 and not fits(n):
        n = max(Decimal(0), n - QTY_STEP)
    while fits(n + QTY_STEP):
        n += QTY_STEP
    return whole(n) if whole_shares else n


# --- filling ------------------------------------------------------------------------------


def _finish(order: Order, status: str, note: str, shares: Decimal = Decimal(0),
            price=None) -> FillResult:
    order.status = status
    order.note = note
    return FillResult(order.id, status, shares, price, note)


def _fill_price(order: Order, b: Bar) -> Decimal | None:
    """The price `order` fills at on bar `b`, or None if its limit was not reached."""
    open_ = px(b.open)
    if order.order_type == "MARKET":
        return open_
    limit = px(order.limit_price)
    if order.side in ("BUY", "COVER"):
        return min(open_, limit) if px(b.low) <= limit else None
    return max(open_, limit) if px(b.high) >= limit else None


def _stop_at_fill(order: Order, price: Decimal,
                  direction: str = LONG) -> tuple[Decimal | None, str]:
    if order.stop_mode == "PCT":
        return stop_for(price, order.stop_value, direction), ""
    if order.stop_mode == "PRICE":
        stop = px(order.stop_value)
        if direction == SHORT:
            return (None, STOP_BELOW_FILL) if stop <= price else (stop, "")
        return (None, STOP_ABOVE_FILL) if stop >= price else (stop, "")
    return None, ""


def _reason(order: Order) -> str:
    return order.trigger or ("SIGNAL" if order.signal_id else "MANUAL")


def _fill_sell(s: Session, order: Order, price: Decimal, d: date, fx: FxResult,
               commission: Decimal) -> FillResult:
    pos = s.get(Position, order.position_id) if order.position_id is not None else None
    if pos is None or pos.status != "OPEN":
        return _finish(order, "REJECTED", POSITION_CLOSED)
    n = min(order.shares, pos.shares)
    note = (f"reduced from {qty_str(order.shares)} shares: position holds {qty_str(n)}"
            if n < order.shares else "")
    trade = sell_shares(
        s, pos, n, price=price, on=d, reason=_reason(order), commission=commission, fx_rate=fx.rate,
    )
    return _finish(order, "FILLED", note, trade.shares, trade.price)


def _merge_target(s: Session, order: Order) -> Position | None:
    """The account's OPEN app-made position in the symbol, in the order's direction, for
    the order's strategy.

    Claude's buys never merge, and Claude's positions are never a merge target.
    """
    if order.created_by == "claude":
        return None
    strategy_match = (Position.strategy_id.is_(None) if order.strategy_id is None
                      else Position.strategy_id == order.strategy_id)
    return s.scalar(select(Position).where(
        Position.account_id == order.account_id, Position.status == "OPEN",
        Position.source == "APP", Position.created_by.is_(None), Position.symbol_id == order.symbol_id,
        Position.direction == DIRECTION_OF[order.side], strategy_match,
    ).order_by(Position.id).limit(1))


def _fill_buy(s: Session, order: Order, sym: Symbol, price: Decimal, d: date, fx: FxResult,
              commission: Decimal, fee: FxFee) -> FillResult:
    usd = sym.currency == "USD"
    # Never fund a fill on d with cash dated after d, nor spend cash a later entry needs.
    # convert() checks all-time balances, which are >= these, so it cannot then refuse.
    bal = spendable(s, d, account_id=order.account_id)
    n = min(order.shares, max_affordable_shares(price, sym.currency, bal, fx.rate, fee,
                                                 commission,
                                                 whole_shares=order.shares == whole(order.shares)))
    if n <= 0:
        return _finish(order, "REJECTED", NO_CASH)
    notes = [f"reduced from {qty_str(order.shares)} shares: {NO_CASH}"] if n < order.shares else []
    stop, stop_note = _stop_at_fill(order, price)
    if stop_note:
        notes.append(stop_note)

    pos = _merge_target(s, order)
    if pos is None:
        pos = Position(account_id=order.account_id, strategy_id=order.strategy_id,
                       symbol_id=sym.id, shares=Decimal(0), avg_cost=price, opened_on=d,
                       status="OPEN", source="APP", created_by=order.created_by,
                       reason=order.reason)
        s.add(pos)
    total = qty(pos.shares + n)
    pos.avg_cost = px((pos.avg_cost * pos.shares + price * n) / total)
    pos.shares = total
    pos.stop_price = stop  # the newest ticket's stop replaces the position's
    s.flush()

    trade = Trade(
        position_id=pos.id, side="BUY", shares=n, price=price, currency=sym.currency,
        fill_date=d, reason=_reason(order),
        commission=commission, fx_rate=fx.rate if usd else Decimal(1),
    )
    s.add(trade)
    s.flush()

    book_buy_cash(s, account_id=order.account_id, trade_id=trade.id, currency=sym.currency,
                  cost=cash(price * n), commission=commission, bal=bal, rate=fx.rate, fee=fee,
                  on=d)
    order.position_id = pos.id
    if order.signal_id is not None:
        _act_on_signal(s, order.signal_id, order.account_id, pos.id)
    s.flush()
    return _finish(order, "FILLED", "; ".join(notes), n, price)


def short_cap_room_shares(s: Session, account_id: int, price: Decimal, d: date,
                          fx: FxResult | None, rate: Decimal, max_short_pct: Decimal | None,
                          whole_shares: bool) -> Decimal:
    """Shares at `price` (`rate` to CAD) the account's short cap leaves room for on `d`:
    max_short_pct of the total less the shorts held (no cap: unlimited). Shared by the
    investing and day fills."""
    if max_short_pct is None:
        return Decimal("Infinity")
    from invstr.paper.valuation import account_value, short_room_cad  # valuation imports positions
    room_cad = short_room_cad(account_value(s, d, fx, account_id=account_id), max_short_pct)
    if room_cad <= 0:
        return Decimal(0)
    n = qty(room_cad / (price * rate))
    return whole(n) if whole_shares else n


def _fill_short(s: Session, order: Order, sym: Symbol, price: Decimal, d: date,
                fx: FxResult, commission: Decimal, fee: FxFee) -> FillResult:
    usd = sym.currency == "USD"
    settings = account_settings(s, order.account_id)
    if not settings.short_enabled:  # turned off after the order was placed
        return _finish(order, "REJECTED", SHORTING_OFF)
    margin_pct = settings.short_margin_pct
    whole_shares = order.shares == whole(order.shares)
    bal = spendable(s, d, account_id=order.account_id)
    by_cash = max_short_shares(price, sym.currency, bal, fx.rate, fee, commission, margin_pct,
                               whole_shares=whole_shares)
    by_cap = short_cap_room_shares(s, order.account_id, price, d, fx,
                                   fx.rate if usd else Decimal(1), settings.max_short_pct,
                                   whole_shares)
    n = min(order.shares, by_cash, by_cap)
    if n <= 0:
        return _finish(order, "REJECTED", SHORT_CAP if by_cap <= 0 else NO_CASH)
    notes = []
    if n < order.shares:
        why = SHORT_CAP if by_cap < by_cash else NO_CASH
        notes.append(f"reduced from {qty_str(order.shares)} shares: {why}")
    stop, stop_note = _stop_at_fill(order, price, SHORT)
    if stop_note:
        notes.append(stop_note)

    proceeds = cash(price * n)
    margin = short_margin(price, n, margin_pct)
    pos = _merge_target(s, order)
    if pos is None:
        pos = Position(account_id=order.account_id, strategy_id=order.strategy_id,
                       symbol_id=sym.id, shares=Decimal(0), avg_cost=price, opened_on=d,
                       status="OPEN", source="APP", created_by=order.created_by,
                       reason=order.reason, direction=SHORT, collateral=Decimal("0.00"))
        s.add(pos)
    total = qty(pos.shares + n)
    pos.avg_cost = px((pos.avg_cost * pos.shares + price * n) / total)
    pos.shares = total
    pos.stop_price = stop  # the newest ticket's stop replaces the position's
    s.flush()

    trade = Trade(
        position_id=pos.id, side="SHORT", shares=n, price=price, currency=sym.currency,
        fill_date=d, reason=_reason(order),
        commission=commission, fx_rate=fx.rate if usd else Decimal(1),
    )
    s.add(trade)
    s.flush()

    book_short_cash(s, account_id=order.account_id, trade_id=trade.id, position_id=pos.id,
                    currency=sym.currency, proceeds=proceeds, margin=margin,
                    commission=commission, bal=bal, rate=fx.rate, fee=fee, on=d)
    # Locked only now: the margin conversion above must not see it locked before the
    # proceeds are booked.
    pos.collateral = cash((pos.collateral or Decimal(0)) + proceeds + margin)
    order.position_id = pos.id
    if order.signal_id is not None:
        _act_on_signal(s, order.signal_id, order.account_id, pos.id)
    s.flush()
    return _finish(order, "FILLED", "; ".join(notes), n, price)


def fill_orders_for(s: Session, d: date, fx: FxResult, *, account_id: int) -> list[FillResult]:
    """Fill the account's PENDING orders due by `d` on `d`'s bar; no bar on `d` waits.

    Sells and covers first (freeing cash), then buys and shorts in placement order. A limit not reached
    expires a DAY order and leaves a GTC one pending. Only flushes; the caller owns the
    transaction.
    """
    settings = account_settings(s, account_id)
    commission = cash(settings.commission_per_trade)
    fee = fx_fee_of(s, account_id)
    due = s.execute(
        select(Order, Symbol)
        .join(Symbol, Symbol.id == Order.symbol_id)
        .where(Order.account_id == account_id, Order.status == "PENDING", Order.fill_on <= d)
        .order_by(Order.id)
    ).all()
    ready = [(o, sym, b) for o, sym in due if (b := bar_on(s, sym.id, d)) is not None]
    closing = [r for r in ready if r[0].side in CLOSING_SIDES]
    opening = [r for r in ready if r[0].side in OPENING_SIDES]

    results: list[FillResult] = []
    for order, sym, b in closing + opening:
        price = _fill_price(order, b)
        if price is None:
            if order.tif == "DAY":
                results.append(_finish(order, "EXPIRED", LIMIT_NOT_REACHED))
            continue
        if order.side in CLOSING_SIDES:
            results.append(_fill_sell(s, order, price, d, fx, commission))
        elif order.side == "SHORT":
            results.append(_fill_short(s, order, sym, price, d, fx, commission, fee))
        else:
            results.append(_fill_buy(s, order, sym, price, d, fx, commission, fee))
    s.flush()
    return results
