"""Open positions, per-symbol exposure, and selling shares (shared by sell orders and stops)."""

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


def sell_shares(
    s: Session,
    pos: Position,
    shares: int,
    *,
    price: Decimal,
    on: date,
    reason: str,
    commission: Decimal,
    fx_rate: Decimal,
) -> Trade:
    """Sell `shares` of the position at `price`; proceeds stay in the stock's currency.

    A partial sell leaves the position OPEN with fewer shares (avg_cost unchanged). A full
    sell closes it (its shares stay as last held) and supersedes its NEW sell signals.
    Buy commissions are spread over the sells: each takes its share of what earlier sells
    have not yet allocated, and the closing sell takes the rest, so realized P&L across
    partial sells counts every buy commission exactly once.
    """
    if pos.status != "OPEN":
        raise ValueError(f"position {pos.id} is not open")
    if not 1 <= shares <= pos.shares:
        raise ValueError(f"cannot sell {shares} of {pos.shares} shares")
    full = shares == pos.shares
    ccy = s.get(Symbol, pos.symbol_id).currency
    price = px(price)
    proceeds = cash(price * shares)
    # Never let commission drive the as-of or the all-time balance negative.
    available = spendable(s, on, account_id=pos.account_id)[ccy] + proceeds
    commission = max(Decimal("0.00"), min(cash(commission), available))
    unallocated = _trade_sum(s, Trade.commission, pos.id, "BUY") - _trade_sum(
        s, Trade.buy_commission_alloc, pos.id, "SELL")
    alloc = unallocated if full else cash(unallocated * shares / pos.shares)
    trade = Trade(
        position_id=pos.id, side="SELL", shares=shares, price=price, currency=ccy,
        fill_date=on, reason=reason, commission=commission, buy_commission_alloc=alloc,
        # P&L net of commissions (avg_cost stays price-only for the stop).
        realized_pnl=cash((price - pos.avg_cost) * shares - commission - alloc),
        fx_rate=fx_rate if ccy == "USD" else Decimal(1),
    )
    s.add(trade)
    s.flush()
    s.add(CashEntry(account_id=pos.account_id, date=on, currency=ccy, amount=proceeds,
                    kind="SELL", trade_id=trade.id))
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
        pos.shares -= shares
    s.flush()
    return trade


def _trade_sum(s: Session, column, position_id: int, side: str) -> Decimal:
    return sum(s.scalars(select(column).where(Trade.position_id == position_id,
                                              Trade.side == side)), Decimal(0))


def apply_split(s: Session, symbol_id: int, ratio: Fraction) -> int:
    """Re-express every OPEN position in the symbol in post-split units; returns the count.

    `ratio` is new shares per old share. Shares are floored (a fractional post-split share
    is dropped, no cash in lieu); avg_cost and stop_price are divided by the ratio. Pending
    orders are left as typed. Only flushes.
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
