"""Automatic paper trading: an account with `auto_trade` on places orders for its signals.

Paper only: it goes through `place_order`, like the ticket. Sells come first (only of
positions the signal's own strategy opened), then the buys `fundable_flags` can fund.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.orm import Session

from invstr.accounts import get_account
from invstr.calendar import RUN_TIME, TORONTO
from invstr.engine.signals import fundable_flags, visible_signals
from invstr.models import Position, Signal, Symbol
from invstr.paper.orders import DuplicateOrder, OrderRequest, place_order


def auto_trade(s: Session, d: date, *, account_id: int) -> list[str]:
    """Place the account's automatic orders for market date `d`; returns run-message notes.

    Orders are placed as of `d` at the run time, so they fill at the next session's open.
    One refused order is noted and skipped, never failing the run. Flushes; the caller
    commits.
    """
    if not get_account(s, account_id).auto_trade:
        return []
    return trade_signals(s, d, account_id=account_id,
                         signals=visible_signals(s, account_id=account_id, today=d))


def trade_signals(s: Session, d: date, *, account_id: int, signals: list[Signal]) -> list[str]:
    """Place orders for `signals` as of `d`: sells of positions their strategy owns, then the
    buys `fundable_flags` can fund, strongest first, as MARKET DAY orders. Refusals are
    notes. Flushes; the caller commits."""
    now = datetime.combine(d, RUN_TIME, tzinfo=TORONTO)
    notes: list[str] = []

    name = get_account(s, account_id).name

    def place(req: OrderRequest, label: str) -> None:
        sym = s.get(Symbol, req.symbol_id)
        try:  # place_order raises before it adds anything, so a refusal leaves no trace
            place_order(s, req, account_id=account_id, now=now, allow_replay=True)
        except (ValueError, DuplicateOrder) as e:
            notes.append(f"auto ({name}): skipped {sym.ticker if sym else req.symbol_id} {label}: {e}")

    for sig in signals:
        if sig.side != "SELL":
            continue
        pos = s.get(Position, sig.position_id)
        if pos is None or pos.strategy_id != sig.strategy_id or pos.source != "APP":
            continue
        place(OrderRequest("SELL", pos.symbol_id, pos.shares, position_id=pos.id,
                           signal_id=sig.id), "sell")
    buys = [sig for sig in signals if sig.side == "BUY" and sig.run_date == d]
    for view in fundable_flags(s, buys, d, account_id=account_id):
        if view.fundable and view.sizing is not None:
            sig = view.signal
            place(OrderRequest("BUY", sig.symbol_id, view.sizing.shares, signal_id=sig.id),
                  "buy")
    return notes
