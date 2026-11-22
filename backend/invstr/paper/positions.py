"""Open positions, per-symbol exposure, and closing a position (shared by sells and stops)."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import EllipsisType

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from invstr.models import CashEntry, Position, Signal, Symbol, Trade
from invstr.money import cash, px
from invstr.paper.cash import spendable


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
        else:
            planned += p.shares * (p.avg_cost - p.stop_price) * fx
        exposure += p.shares * price * fx
    return planned, exposure


def close_position(
    s: Session,
    pos: Position,
    *,
    price: Decimal,
    on: date,
    reason: str,
    commission: Decimal,
    fx_rate: Decimal,
) -> Trade:
    """Sell the whole position at `price`; proceeds stay in the stock's currency."""
    if pos.status != "OPEN":
        raise ValueError(f"position {pos.id} is not open")
    ccy = s.get(Symbol, pos.symbol_id).currency
    price = px(price)
    proceeds = cash(price * pos.shares)
    # Never let commission drive the as-of or the all-time balance negative.
    available = spendable(s, on, account_id=pos.account_id)[ccy] + proceeds
    commission = max(Decimal("0.00"), min(cash(commission), available))
    buy_commissions = sum(
        s.scalars(select(Trade.commission).where(
            Trade.position_id == pos.id, Trade.side == "BUY")),
        Decimal(0),
    )
    trade = Trade(
        position_id=pos.id, side="SELL", shares=pos.shares, price=price, currency=ccy,
        fill_date=on, reason=reason, commission=commission,
        # P&L net of every commission on the position (avg_cost stays price-only for the stop).
        realized_pnl=cash((price - pos.avg_cost) * pos.shares - commission - buy_commissions),
        fx_rate=fx_rate if ccy == "USD" else Decimal(1),
    )
    s.add(trade)
    s.flush()
    s.add(CashEntry(account_id=pos.account_id, date=on, currency=ccy, amount=proceeds, kind="SELL", trade_id=trade.id))
    if commission > 0:
        s.add(CashEntry(account_id=pos.account_id, date=on, currency=ccy, amount=-commission, kind="COMMISSION",
                        trade_id=trade.id))
    pos.status = "CLOSED"
    pos.closed_on = on
    # A sell signal for a position that no longer exists is no longer actionable.
    s.execute(
        update(Signal)
        .where(Signal.position_id == pos.id, Signal.status == "NEW")
        .values(status="SUPERSEDED")
        .execution_options(synchronize_session="fetch")
    )
    s.flush()
    return trade


def apply_split(s: Session, symbol_id: int, ratio: Fraction) -> int:
    """Re-express every OPEN position in the symbol in post-split units; returns the count.

    `ratio` is new shares per old share. Shares are floored (a fractional post-split share
    is dropped, no cash in lieu); avg_cost and stop_price are divided by the ratio. Pending
    orders need nothing: they are sized at fill. Only flushes.
    """
    num, den = Decimal(ratio.numerator), Decimal(ratio.denominator)
    rows = list(s.scalars(
        select(Position).where(Position.status == "OPEN", Position.symbol_id == symbol_id)))
    for p in rows:
        p.shares = math.floor(p.shares * ratio)
        p.avg_cost = px(p.avg_cost * den / num)
        if p.stop_price is not None:
            p.stop_price = px(p.stop_price * den / num)
    s.flush()
    return len(rows)
