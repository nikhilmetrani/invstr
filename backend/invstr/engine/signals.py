"""Daily signal generation and funding flags. Only flushes; the caller owns the transaction."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.data.store import get_frame
from invstr.fees import cad_needed_for_usd, fx_fee_of
from invstr.models import Order, Position, Signal, Strategy, Symbol, WatchlistItem
from invstr.money import D, cash, px
from invstr.paper.cash import balances
from invstr.paper.orders import NO_CASH, max_affordable_shares
from invstr.paper.positions import exposure_for_symbol
from invstr.paper.valuation import account_value, fx_on_or_before
from invstr.sizing import Sizing, SizingInput, size_position
from invstr.strategy.rules import StrategyDef, buy_mask, operand_series, sell_mask, strength

NO_ROOM = "no room under risk limits"


def _open_positions_of_strategy(s: Session, strategy_id: int) -> list[Position]:
    """OPEN positions of the strategy in any account."""
    return list(s.scalars(select(Position).where(
        Position.status == "OPEN", Position.strategy_id == strategy_id).order_by(Position.id)))


def universe(s: Session) -> list[Symbol]:
    """Every symbol on any watchlist."""
    return list(s.scalars(
        select(Symbol)
        .where(Symbol.id.in_(select(WatchlistItem.symbol_id)))
        .order_by(Symbol.id)
    ))


def _upsert(s: Session, d: date, strategy_id: int, symbol_id: int, side: str, *, close: Decimal,
            indicator_value: float | None, rank_score: float, late: bool,
            position_id: int | None) -> Signal:
    sig = s.scalar(select(Signal).where(
        Signal.run_date == d, Signal.strategy_id == strategy_id,
        Signal.symbol_id == symbol_id, Signal.side == side))
    if sig is None:
        sig = Signal(run_date=d, strategy_id=strategy_id, symbol_id=symbol_id, side=side,
                     status="NEW")
        s.add(sig)
    # A rerun refreshes the numbers but never resurrects an ACTED/SKIPPED signal.
    sig.close = close
    sig.indicator_value = indicator_value
    sig.rank_score = rank_score
    sig.late = late
    sig.position_id = position_id if position_id is not None else sig.position_id
    s.flush()
    s.execute(
        update(Signal)
        .where(Signal.run_date < d, Signal.strategy_id == strategy_id,
               Signal.symbol_id == symbol_id, Signal.side == side, Signal.status == "NEW")
        .values(status="SUPERSEDED")
        .execution_options(synchronize_session="fetch")
    )
    return sig


def _num(x) -> float | None:
    f = float(x)
    return None if math.isnan(f) else f


def generate_signals(s: Session, d: date, *, late: bool) -> list[Signal]:
    out: list[Signal] = []
    strategies = list(s.scalars(select(Strategy).where(Strategy.active.is_(True))
                                .order_by(Strategy.id)))
    symbols = universe(s)
    for st in strategies:
        sd = StrategyDef.model_validate(st.definition)
        first_left = sd.buy_all[0].left

        held = {p.symbol_id for p in _open_positions_of_strategy(s, st.id)}
        pending_buys = set(s.scalars(select(Order.symbol_id).where(
            Order.status == "PENDING", Order.side == "BUY", Order.strategy_id == st.id)))
        pending_sell_pos = set(s.scalars(select(Order.position_id).where(
            Order.status == "PENDING", Order.side == "SELL", Order.position_id.is_not(None))))

        for sym in symbols:
            if sym.id in held or sym.id in pending_buys:
                continue
            df = get_frame(s, sym.id, d)
            if d not in df.index:
                continue
            if not bool(buy_mask(sd, df).loc[d]):
                continue
            rank = _num(strength(sd, df).loc[d])
            if rank is None:
                continue
            ind = _num(operand_series(first_left, df).loc[d])
            out.append(_upsert(
                s, d, st.id, sym.id, "BUY", close=px(D(str(df.loc[d, "close"]))),
                indicator_value=ind, rank_score=rank, late=late, position_id=None))

        for pos in _open_positions_of_strategy(s, st.id):
            if pos.id in pending_sell_pos:
                continue
            df = get_frame(s, pos.symbol_id, d)
            if d not in df.index or not bool(sell_mask(sd, df).loc[d]):
                continue
            ind = _num(operand_series(first_left, df).loc[d])
            out.append(_upsert(
                s, d, st.id, pos.symbol_id, "SELL", close=px(D(str(df.loc[d, "close"]))),
                indicator_value=ind, rank_score=0.0, late=late, position_id=pos.id))
    return out


@dataclass
class SignalView:
    signal: Signal
    sizing: Sizing | None
    cost_cad: Decimal | None
    fundable: bool
    # NO_ROOM when risk/concentration limits leave 0 shares, NO_CASH when cash runs out;
    # None when fundable or when it cannot be sized (no USD/CAD rate, invalid price).
    unfundable_reason: str | None = None


def fundable_flags(s: Session, signals: list[Signal], today: date, *,
                   account_id: int) -> list[SignalView]:
    """Walk NEW buys strongest first, spending a copy of the account's cash balances."""
    settings = account_settings(s, account_id)
    fee = fx_fee_of(s, account_id)
    bal = balances(s, as_of=today, account_id=account_id)
    fxr = fx_on_or_before(s, today)
    rate = fxr.rate if fxr is not None else None
    portfolio = account_value(s, today, account_id=account_id).total_cad
    commission = cash(settings.commission_per_trade)
    views: dict[int, SignalView] = {}

    for i, sig in enumerate(signals):
        if not (sig.side == "BUY" and sig.status == "NEW"):
            views[i] = SignalView(sig, None, None, True)

    buys = sorted((i for i in range(len(signals)) if i not in views),
                  key=lambda i: -signals[i].rank_score)
    for i in buys:
        sig = signals[i]
        sym = s.get(Symbol, sig.symbol_id)
        usd = sym.currency == "USD"
        if usd and rate is None:
            views[i] = SignalView(sig, None, None, False)
            continue
        fx_to_cad = rate if usd else Decimal(1)
        planned, exposure = exposure_for_symbol(s, sym.id, sig.close, fx_to_cad,
                                                account_id=account_id,
                                                stop_pct=settings.stop_pct)
        try:
            sizing = size_position(SizingInput(
                portfolio_value_cad=portfolio, risk_pct=settings.risk_pct,
                concentration_pct=settings.concentration_pct, stop_pct=settings.stop_pct,
                price=sig.close, fx_to_cad=fx_to_cad,
                existing_planned_loss_cad=planned, existing_exposure_cad=exposure))
        except ValueError:
            views[i] = SignalView(sig, None, None, False)
            continue
        n = sizing.shares
        if n <= 0:
            views[i] = SignalView(sig, sizing, None, False, NO_ROOM)
            continue
        if max_affordable_shares(sig.close, sym.currency, bal, rate or Decimal(1),
                                 fee, commission) < n:
            views[i] = SignalView(sig, sizing, None, False, NO_CASH)
            continue
        need = cash(sig.close * n) + commission
        if not usd:
            bal["CAD"] -= need
            cost_cad = need
        else:
            from_usd = min(need, bal["USD"])
            shortfall = need - from_usd
            conv = cad_needed_for_usd(shortfall, rate, fee) if shortfall > 0 else Decimal(0)
            bal["USD"] -= from_usd
            bal["CAD"] -= conv
            cost_cad = cash(from_usd * rate) + conv
        views[i] = SignalView(sig, sizing, cost_cad, True)
    return [views[i] for i in range(len(signals))]
