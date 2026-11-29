"""Open positions, per-symbol exposure, and selling shares (shared by sell orders and stops)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from types import EllipsisType

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from invstr.direction import CLOSE_SIDE, OPEN_SIDE, SHORT
from invstr.direction import gain as direction_gain
from invstr.models import (
    CashEntry,
    HoldingPlan,
    Order,
    PlanEvent,
    PlanStep,
    Position,
    Signal,
    Symbol,
    Trade,
)
from invstr.money import cash, px, qty, qty_str
from invstr.paper.cash import spendable

SPLIT_CANCELLED = "cancelled: split left 0 shares"


def open_positions(
    s: Session, *, account_id: int, strategy_id: int | None | EllipsisType = ...
) -> list[Position]:
    q = select(Position).where(Position.status == "OPEN", Position.account_id == account_id)
    if strategy_id is None:
        q = q.where(Position.strategy_id.is_(None))
    elif strategy_id is not ...:
        q = q.where(Position.strategy_id == strategy_id)
    return list(s.scalars(q.order_by(Position.id)))


def exposure_for_symbol(
    s: Session, symbol_id: int, price: Decimal, fx: Decimal, *, account_id: int,
    stop_pct: Decimal,
) -> tuple[Decimal, Decimal]:
    """(planned_loss_cad, exposure_cad) over the account's OPEN positions in the symbol.

    Planned loss is measured from cost basis: shares x (avg_cost - stop_price) x fx. A
    position without a stop counts shares x price x fx x stop_pct / 100.
    """
    planned = Decimal(0)
    exposure = Decimal(0)
    rows = s.scalars(
        select(Position).where(Position.status == "OPEN", Position.symbol_id == symbol_id,
                               Position.account_id == account_id)
    )
    for p in rows:
        if p.stop_price is None:
            planned += p.shares * price * fx * stop_pct / 100
        elif p.direction == SHORT:
            planned += p.shares * (p.stop_price - p.avg_cost) * fx
        else:
            planned += p.shares * (p.avg_cost - p.stop_price) * fx
        exposure += p.shares * price * fx
    return planned, exposure


def sell_shares(
    s: Session,
    pos: Position,
    shares: Decimal,
    *,
    price: Decimal,
    on: date,
    reason: str,
    commission: Decimal,
    fx_rate: Decimal,
    filled_at: datetime | None = None,
) -> Trade:
    """Sell `shares` of the position at `price`; proceeds stay in the stock's currency.

    On a SHORT position this is a cover: the trade side is COVER, the cost leaves cash
    (never refused for cash, the balance may go negative) and the position's collateral is
    released (all of it on a full cover, else pro rata).

    A partial sell leaves the position OPEN with fewer shares (avg_cost unchanged). A full
    sell closes it (its shares stay as last held) and supersedes its NEW sell signals.
    `filled_at` is the fill time of a day trade (naive UTC), None for daily trades.

    Realized P&L across partial sells sums exactly to one full sell of the same shares:
    - the price gain is booked as the cent difference of the position's cumulative
      unrounded gain ((price - avg_cost) x shares over its sells), so per-sell rounding
      never accumulates;
    - buy commissions are spread over the sells: each takes its share of what earlier
      sells have not yet allocated, and the closing sell takes the rest.
    """
    if pos.status != "OPEN":
        raise ValueError(f"position {pos.id} is not open")
    if not 0 < shares <= pos.shares:
        raise ValueError(f"cannot sell {qty_str(shares)} of {qty_str(pos.shares)} shares")
    full = shares == pos.shares
    ccy = s.get(Symbol, pos.symbol_id).currency
    price = px(price)
    short = pos.direction == SHORT
    close_side = CLOSE_SIDE[pos.direction]
    proceeds = cash(price * shares)
    released = released_collateral(pos, shares)
    # Never let commission drive the as-of or the all-time balance negative. Computed before
    # the collateral is reduced: spendable still counts it as locked, so the release is added.
    available = spendable(s, on, account_id=pos.account_id)[ccy] + (
        released - proceeds if short else proceeds)
    commission = max(Decimal("0.00"), min(cash(commission), available))
    gain, alloc = _close_parts(s, pos, shares, price)
    trade = Trade(
        position_id=pos.id, side=close_side, shares=shares, price=price, currency=ccy,
        fill_date=on, reason=reason, commission=commission, buy_commission_alloc=alloc,
        avg_cost=pos.avg_cost,
        # P&L net of commissions (avg_cost stays price-only for the stop).
        realized_pnl=gain - commission - alloc,
        fx_rate=fx_rate if ccy == "USD" else Decimal(1), filled_at=filled_at,
    )
    s.add(trade)
    s.flush()
    s.add(CashEntry(account_id=pos.account_id, date=on, currency=ccy,
                    amount=-proceeds if short else proceeds, kind=close_side,
                    trade_id=trade.id, position_id=pos.id if short else None))
    if commission > 0:
        s.add(CashEntry(account_id=pos.account_id, date=on, currency=ccy, amount=-commission,
                        kind="COMMISSION", trade_id=trade.id))
    if full:
        pos.status = "CLOSED"
        pos.closed_on = on
        # A sell signal for a position that no longer exists is no longer actionable.
        s.execute(
            update(Signal)
            .where(Signal.position_id == pos.id, Signal.status == "NEW")
            .values(status="SUPERSEDED")
            .execution_options(synchronize_session="fetch")
        )
    else:
        pos.shares = qty(pos.shares - shares)
    if short:
        pos.collateral = cash((pos.collateral or Decimal("0.00")) - released)
    s.flush()
    return trade


def released_collateral(pos: Position, shares: Decimal) -> Decimal:
    """The collateral a cover of `shares` releases: all of it on a full cover, else pro
    rata (0 for a long)."""
    if pos.direction != SHORT:
        return Decimal("0.00")
    held = pos.collateral or Decimal("0.00")
    return held if shares == pos.shares else cash(held * shares / pos.shares)


def _close_parts(s: Session, pos: Position, shares: Decimal,
                 price: Decimal) -> tuple[Decimal, Decimal]:
    """(price gain, opening commissions allocated) of closing `shares` of the position at
    `price`, as sell_shares books them."""
    open_side, close_side = OPEN_SIDE[pos.direction], CLOSE_SIDE[pos.direction]
    unallocated = _trade_sum(s, Trade.commission, pos.id, open_side) - _trade_sum(
        s, Trade.buy_commission_alloc, pos.id, close_side)
    alloc = unallocated if shares == pos.shares else cash(unallocated * shares / pos.shares)
    before = _cumulative_gain(s, pos.id, pos.direction)
    gain = cash(before + direction_gain(pos.direction, shares, pos.avg_cost, price)) - cash(before)
    return gain, alloc


def realized_if_closed(s: Session, pos: Position, shares: Decimal, price: Decimal,
                       commission: Decimal) -> Decimal:
    """The realized P&L (net of commissions) a sell or cover of `shares` at `price` would book."""
    gain, alloc = _close_parts(s, pos, shares, px(price))
    return gain - cash(commission) - alloc


def _cumulative_gain(s: Session, position_id: int, direction: str = "LONG") -> Decimal:
    """Unrounded gain ((price - avg_cost) x shares, sign-flipped for a short) over the
    position's earlier sells or covers."""
    total = Decimal(0)
    for t in s.scalars(select(Trade).where(Trade.position_id == position_id,
                                           Trade.side == CLOSE_SIDE[direction])):
        if t.avg_cost is None:  # a Plan 1 sell: only its rounded figure is known
            total += t.realized_pnl + t.commission + t.buy_commission_alloc
        else:
            total += direction_gain(direction, t.shares, t.avg_cost, t.price)
    return total


def _trade_sum(s: Session, column, position_id: int, side: str) -> Decimal:
    return sum(s.scalars(select(column).where(Trade.position_id == position_id,
                                              Trade.side == side)), Decimal(0))


def apply_split(s: Session, symbol_id: int, ratio: Fraction, *, on: date | None = None) -> int:
    """Re-express the symbol's OPEN positions and PENDING orders in post-split units.

    `ratio` is new shares per old share; every account is adjusted. Returns the number of
    positions adjusted. Only flushes.
    - Positions: shares x ratio (to 4 decimal places, rounded down); avg_cost and stop_price
      are divided by the ratio. A position left with 0 shares (a reverse split of less than
      0.0001 share) is closed on `on`, so stops never try to sell nothing.
    - Pending orders keep what the ticket meant: shares x ratio the same way (an order left
      with 0 shares is cancelled), limit_price and a PRICE stop are divided by the ratio; a
      PCT stop needs nothing.
    """
    num, den = Decimal(ratio.numerator), Decimal(ratio.denominator)
    rows = list(s.scalars(
        select(Position).where(Position.status == "OPEN", Position.symbol_id == symbol_id)))
    for p in rows:
        p.shares = qty(p.shares * num / den)
        if p.shares == 0:
            p.status, p.closed_on = "CLOSED", on
        p.avg_cost = px(p.avg_cost * den / num)
        if p.stop_price is not None:
            p.stop_price = px(p.stop_price * den / num)
    orders = s.scalars(
        select(Order).where(Order.status == "PENDING", Order.symbol_id == symbol_id))
    for o in orders:
        o.shares = qty(o.shares * num / den)
        if o.shares == 0:
            o.status = "CANCELLED"
            o.note = SPLIT_CANCELLED
            continue
        if o.limit_price is not None:
            o.limit_price = px(o.limit_price * den / num)
        if o.stop_mode == "PRICE" and o.stop_value is not None:
            o.stop_value = px(o.stop_value * den / num)
    _split_plans(s, symbol_id, num, den, on)
    s.flush()
    return len(rows)


def _split_plans(s: Session, symbol_id: int, num: Decimal, den: Decimal,
                 on: date | None) -> None:
    """Re-express every account's plan on the symbol: exit price, PRICE triggers, share steps."""
    for plan in s.scalars(select(HoldingPlan).where(HoldingPlan.symbol_id == symbol_id)):
        if plan.exit_price is not None:
            plan.exit_price = px(plan.exit_price * den / num)
        for st in s.scalars(select(PlanStep).where(
                PlanStep.plan_id == plan.id, PlanStep.status.in_(("WAITING", "READY")))):
            if st.amount_kind == "SHARES":
                st.amount = qty(st.amount * num / den)
            if st.trigger.get("kind") == "PRICE":
                value = px(Decimal(str(st.trigger["value"])) * den / num)
                st.trigger = {**st.trigger, "value": str(value)}
        s.add(PlanEvent(plan_id=plan.id, date=on or date.today(), kind="SPLIT",
                        text=f"Split {num}:{den}: exit price, price triggers and share steps rescaled"))
