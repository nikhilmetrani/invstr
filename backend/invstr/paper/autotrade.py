"""Automatic paper trading: an account with `auto_trade` on places orders for its signals.

Paper only: it goes through `place_order`, like the ticket. Closes come first (sells and
covers, only of positions the signal's own strategy opened), then the entries (buys and
shorts) `fundable_flags` can fund, of the stocks the account may trade that day in that
direction (`account_stocks.stocks_for`).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.orm import Session

from invstr.account_stocks import stocks_for
from invstr.accounts import get_account
from invstr.calendar import RUN_TIME, TORONTO
from invstr.direction import CLOSING_SIDES, DIRECTION_OF, OPENING_SIDES
from invstr.engine.signals import fundable_flags, visible_signals
from invstr.models import Position, Signal, Symbol
from invstr.paper.orders import DuplicateOrder, OrderRequest, place_order


def auto_trade(s: Session, d: date, *, account_id: int,
               allowed: set[int] | None = None) -> list[str]:
    """Place the account's automatic orders for market date `d`; returns run-message notes.

    Orders are placed as of `d` at the run time, so they fill at the next session's open.
    One refused order is noted and skipped, never failing the run. Entries are limited to
    `allowed` (see `trade_signals`). Flushes; the caller commits.
    """
    if not get_account(s, account_id).auto_trade:
        return []
    return trade_signals(s, d, account_id=account_id, allowed=allowed,
                         signals=visible_signals(s, account_id=account_id, today=d))


def trade_signals(s: Session, d: date, *, account_id: int, signals: list[Signal],
                  allowed: set[int] | None = None) -> list[str]:
    """Place orders for `signals` as of `d`: sells and covers of positions their strategy
    owns, then the buys and shorts `fundable_flags` can fund, strongest first, as MARKET DAY
    orders. Entries are only of the stocks in `allowed`; without it, of a live account's
    `stocks_for` on `d` in the entry's direction (a REPLAY account's entries aren't limited:
    its replay passes the set it trades). Closes are never limited. Refusals are notes.
    Flushes; the caller commits."""
    now = datetime.combine(d, RUN_TIME, tzinfo=TORONTO)
    notes: list[str] = []

    acc = get_account(s, account_id)
    name = acc.name
    by_direction: dict[str, set[int] | None] = {}

    def allowed_for(direction: str) -> set[int] | None:
        if allowed is not None or acc.kind == "REPLAY":
            return allowed
        if direction not in by_direction:
            by_direction[direction] = stocks_for(s, acc, d, direction=direction)
        return by_direction[direction]

    def place(req: OrderRequest, label: str) -> None:
        sym = s.get(Symbol, req.symbol_id)
        try:  # place_order raises before it adds anything, so a refusal leaves no trace
            place_order(s, req, account_id=account_id, now=now, allow_replay=True)
        except (ValueError, DuplicateOrder) as e:
            notes.append(f"auto ({name}): skipped {sym.ticker if sym else req.symbol_id} {label}: {e}")

    for sig in signals:
        if sig.side not in CLOSING_SIDES:
            continue
        pos = s.get(Position, sig.position_id)
        if pos is None or pos.strategy_id != sig.strategy_id or pos.source != "APP":
            continue
        place(OrderRequest(sig.side, pos.symbol_id, pos.shares, position_id=pos.id,
                           signal_id=sig.id), sig.side.lower())
    entries = []
    for sig in signals:
        if sig.side not in OPENING_SIDES or sig.run_date != d:
            continue
        ok = allowed_for(DIRECTION_OF[sig.side])
        if ok is None or sig.symbol_id in ok:
            entries.append(sig)
    for view in fundable_flags(s, entries, d, account_id=account_id):
        if view.fundable and view.sizing is not None:
            sig = view.signal
            place(OrderRequest(sig.side, sig.symbol_id, view.sizing.shares, signal_id=sig.id),
                  sig.side.lower())
    return notes
