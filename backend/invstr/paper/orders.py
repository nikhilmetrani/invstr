"""Paper orders: placing, cancelling and filling at the next open."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_FLOOR, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.app_settings import AppSettings
from invstr.calendar import next_fill_date
from invstr.data.store import FxResult, bar_on
from invstr.models import CashEntry, Order, Position, Signal, Symbol, Trade
from invstr.money import D, cash, px
from invstr.paper.cash import InsufficientCash, convert, spendable
from invstr.paper.positions import close_position, exposure_for_symbol
from invstr.paper.valuation import account_value, fx_on_or_before
from invstr.sizing import SizingInput, size_position, stop_for

NO_ROOM = "no room under risk limits"
NO_CASH = "not enough cash"


class DuplicateOrder(Exception):
    pass


@dataclass
class FillResult:
    order_id: int
    status: str
    shares: int
    price: Decimal | None
    note: str


# --- placing / cancelling ---------------------------------------------------------------


def place_order(
    s: Session,
    *,
    side: str,
    symbol_id: int,
    strategy_id: int | None,
    now: datetime,
    signal_id: int | None = None,
    position_id: int | None = None,
    rank_score: float | None = None,
    risk_pct: Decimal | None = None,
    concentration_pct: Decimal | None = None,
) -> Order:
    if side not in ("BUY", "SELL"):
        raise ValueError(f"unknown side: {side!r}")
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise ValueError(f"unknown symbol: {symbol_id}")
    if side == "SELL":
        pos = s.get(Position, position_id) if position_id is not None else None
        if pos is None or pos.status != "OPEN":
            raise ValueError("SELL requires an OPEN position_id")
        if pos.symbol_id != symbol_id:
            raise ValueError("position does not hold this symbol")

    sig = s.get(Signal, signal_id) if signal_id is not None else None
    if signal_id is not None and sig is None:
        raise ValueError(f"unknown signal: {signal_id}")

    pending = select(Order.id).where(Order.status == "PENDING")
    strategy_match = (
        Order.strategy_id.is_(None) if strategy_id is None else Order.strategy_id == strategy_id
    )
    dup = s.scalar(
        pending.where(Order.side == side, Order.symbol_id == symbol_id, strategy_match)
    )
    if dup is None and position_id is not None:
        dup = s.scalar(pending.where(Order.position_id == position_id))
    if dup is not None:
        raise DuplicateOrder(f"order {dup} is already pending")

    order = Order(
        side=side, symbol_id=symbol_id, strategy_id=strategy_id, position_id=position_id,
        signal_id=signal_id, rank_score=rank_score,
        risk_pct=None if risk_pct is None else D(risk_pct),
        concentration_pct=None if concentration_pct is None else D(concentration_pct),
        fill_on=next_fill_date(now, sym.currency), status="PENDING",
    )
    s.add(order)
    if sig is not None:
        sig.status = "ACTED"
    s.flush()
    return order


def cancel_order(s: Session, order_id: int) -> None:
    order = s.get(Order, order_id)
    if order is None or order.status != "PENDING":
        raise ValueError(f"order {order_id} is not pending")
    order.status = "CANCELLED"
    if order.signal_id is not None:
        sig = s.get(Signal, order.signal_id)
        if sig is not None:
            sig.status = "NEW"
    s.flush()


# --- affordability ------------------------------------------------------------------------


def _usd_conversion(usd: Decimal, rate: Decimal, charge_pct: Decimal) -> Decimal:
    """CAD debited to obtain `usd` (amount + charge), rounded exactly as convert() does."""
    cad_amt = cash(usd * rate)
    return cad_amt + cash(cad_amt * charge_pct / 100)


def _fits(n: int, price, currency, bal, rate, charge_pct, commission) -> bool:
    need = cash(price * n) + commission
    if currency == "CAD":
        return bal["CAD"] - need >= 0
    shortfall = need - bal["USD"]
    if shortfall <= 0:
        return True
    return bal["CAD"] - _usd_conversion(shortfall, rate, charge_pct) >= 0


def max_affordable_shares(
    price: Decimal,
    currency: str,
    bal: dict[str, Decimal],
    rate: Decimal,
    charge_pct: Decimal,
    commission: Decimal,
) -> int:
    """Most shares cash can pay for, including commission and any FX conversion charge.

    For USD: usable = USD + CAD / (rate x (1 + charge)). The estimate is then checked with
    the ledger's exact rounding so neither balance can end up negative.
    """
    if price <= 0:
        return 0
    commission = cash(commission)
    if currency == "CAD":
        usable = bal["CAD"] - commission
    else:
        usable = bal["USD"] - commission + bal["CAD"] / (rate * (1 + charge_pct / 100))
    if usable <= 0:
        return 0
    n = int((usable / price).to_integral_value(rounding=ROUND_FLOOR))
    while n > 0 and not _fits(n, price, currency, bal, rate, charge_pct, commission):
        n -= 1
    return n


# --- filling ------------------------------------------------------------------------------


def _finish(order: Order, status: str, note: str, shares: int = 0, price=None) -> FillResult:
    order.status = status
    order.note = note
    return FillResult(order.id, status, shares, price, note)


def _fill_sell(s, order: Order, sym: Symbol, price: Decimal, d: date, fx: FxResult,
               settings: AppSettings) -> FillResult:
    pos = s.get(Position, order.position_id) if order.position_id is not None else None
    if pos is None or pos.status != "OPEN":
        return _finish(order, "REJECTED", "position already closed")
    trade = close_position(
        s, pos, price=price, on=d, reason="SIGNAL" if order.signal_id else "MANUAL",
        commission=settings.commission_per_trade, fx_rate=fx.rate,
    )
    return _finish(order, "FILLED", "", trade.shares, trade.price)


def _fill_buy(s, order: Order, sym: Symbol, price: Decimal, d: date, fx: FxResult,
              settings: AppSettings, portfolio_cad: Decimal) -> FillResult:
    usd = sym.currency == "USD"
    fx_to_cad = fx.rate if usd else Decimal(1)
    planned, exposure = exposure_for_symbol(s, sym.id, price, fx_to_cad)
    try:
        sizing = size_position(SizingInput(
            portfolio_value_cad=portfolio_cad,
            risk_pct=order.risk_pct if order.risk_pct is not None else settings.risk_pct,
            concentration_pct=(order.concentration_pct if order.concentration_pct is not None
                               else settings.concentration_pct),
            stop_pct=settings.stop_pct, price=price, fx_to_cad=fx_to_cad,
            existing_planned_loss_cad=planned, existing_exposure_cad=exposure,
        ))
    except ValueError:
        return _finish(order, "REJECTED", f"invalid fill price {price}")
    if sizing.shares <= 0:
        return _finish(order, "REJECTED", NO_ROOM)

    commission = cash(settings.commission_per_trade)
    # Never fund a fill on d with cash dated after d, nor spend cash a later entry needs.
    # convert() checks all-time balances, which are >= these, so it cannot then refuse.
    bal = spendable(s, d)
    affordable = max_affordable_shares(price, sym.currency, bal, fx.rate,
                                       settings.fx_charge_pct, commission)
    n = min(sizing.shares, affordable)
    if n <= 0:
        return _finish(order, "REJECTED", NO_CASH)
    note = f"reduced from {sizing.shares} shares: {NO_CASH}" if n < sizing.shares else ""

    # Position: merge into the strategy's open one for this symbol, or open a new one.
    strategy_match = (Position.strategy_id.is_(None) if order.strategy_id is None
                      else Position.strategy_id == order.strategy_id)
    pos = s.scalar(select(Position).where(
        Position.status == "OPEN", Position.symbol_id == sym.id, strategy_match))
    if pos is None:
        pos = Position(strategy_id=order.strategy_id, symbol_id=sym.id, shares=0,
                       avg_cost=price, stop_price=stop_for(price, settings.stop_pct),
                       opened_on=d, status="OPEN")
        s.add(pos)
    total = pos.shares + n
    pos.avg_cost = px((pos.avg_cost * pos.shares + price * n) / total)
    pos.shares = total
    pos.stop_price = stop_for(pos.avg_cost, settings.stop_pct)
    s.flush()

    trade = Trade(
        position_id=pos.id, side="BUY", shares=n, price=price, currency=sym.currency,
        fill_date=d, reason="SIGNAL" if order.signal_id else "MANUAL",
        commission=commission, fx_rate=fx_to_cad,
    )
    s.add(trade)
    s.flush()

    cost = cash(price * n)
    if usd:
        shortfall = cost + commission - bal["USD"]
        if shortfall > 0:
            # Guaranteed by max_affordable_shares; re-checked against spendable CAD first.
            if bal["CAD"] - _usd_conversion(shortfall, fx.rate, settings.fx_charge_pct) < 0:
                raise InsufficientCash(f"shortfall conversion for trade {trade.id} unaffordable")
            for e in convert(s, from_ccy="CAD", to_ccy="USD", amount=cash(shortfall),
                             amount_is="to", rate=fx.rate, charge_pct=settings.fx_charge_pct,
                             on=d, note=f"auto-convert for trade {trade.id}"):
                e.trade_id = trade.id
    s.add(CashEntry(date=d, currency=sym.currency, amount=-cost, kind="BUY",
                    trade_id=trade.id))
    if commission > 0:
        s.add(CashEntry(date=d, currency=sym.currency, amount=-commission, kind="COMMISSION",
                        trade_id=trade.id))
    order.position_id = pos.id
    if order.signal_id is not None:
        sig = s.get(Signal, order.signal_id)
        if sig is not None:
            sig.position_id = pos.id
    s.flush()
    return _finish(order, "FILLED", note, n, price)


def fill_orders_for(
    s: Session, d: date, fx: FxResult, settings: AppSettings
) -> list[FillResult]:
    """Fill PENDING orders due by `d` at `d`'s open; orders without a bar on `d` wait.

    Sells first (freeing cash), then buys: manual (NULL rank) first, then strongest first.
    Only flushes; the caller owns the transaction.
    """
    due = s.execute(
        select(Order, Symbol)
        .join(Symbol, Symbol.id == Order.symbol_id)
        .where(Order.status == "PENDING", Order.fill_on <= d)
        .order_by(Order.id)
    ).all()
    ready = []
    for order, sym in due:
        b = bar_on(s, sym.id, d)
        if b is not None:
            ready.append((order, sym, px(b.open)))
    sells = [r for r in ready if r[0].side == "SELL"]
    buys = [r for r in ready if r[0].side == "BUY"]
    buys.sort(key=lambda r: (r[0].rank_score is not None, -(r[0].rank_score or 0.0)))

    results = [_fill_sell(s, o, sym, p, d, fx, settings) for o, sym, p in sells]
    if buys:
        # Portfolio value as at the close before d: previous run day's holdings and rate,
        # plus any cash recorded on non-trading days since (e.g. a weekend deposit).
        before = d - timedelta(days=1)
        portfolio = account_value(s, before, fx_on_or_before(s, before) or fx).total_cad
        results += [_fill_buy(s, o, sym, p, d, fx, settings, portfolio) for o, sym, p in buys]
    s.flush()
    return results
