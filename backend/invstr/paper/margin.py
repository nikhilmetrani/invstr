"""Margin calls: a short whose value at the close reaches its collateral is covered at the
next open."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import get_account
from invstr.calendar import RUN_TIME, TORONTO
from invstr.data.store import bar_on
from invstr.direction import SHORT
from invstr.models import Order, Symbol
from invstr.money import px
from invstr.paper.orders import OrderRequest, cancel_order, place_order
from invstr.paper.positions import open_positions

MARGIN_CALL_NOTE = "margin call: {ticker} ({account}) covers at the next open"


def margin_calls(s: Session, d: date, *, account_id: int,
                 skip_symbols: frozenset[int] | set[int] = frozenset()) -> list[str]:
    """For each OPEN short of the account whose close on `d` x shares is at or above its
    collateral and that has no PENDING cover: cancel its other PENDING orders and place a
    MARKET DAY cover of all its shares (trigger MARGIN_CALL), to fill at the next open.
    Symbols in `skip_symbols` (price history changed unexplained) are left alone. Also an
    investment replay's own step (`allow_replay`). Returns run notes. Only flushes."""
    now = datetime.combine(d, RUN_TIME, tzinfo=TORONTO)
    name = get_account(s, account_id).name
    notes: list[str] = []
    for pos in open_positions(s, account_id=account_id):
        if pos.direction != SHORT or pos.opened_on > d or pos.symbol_id in skip_symbols:
            continue
        b = bar_on(s, pos.symbol_id, d)
        if b is None or px(b.close) * pos.shares < pos.collateral:
            continue
        pending = list(s.scalars(select(Order).where(
            Order.account_id == account_id, Order.status == "PENDING",
            (Order.position_id == pos.id) | (Order.symbol_id == pos.symbol_id))))
        if any(o.side == "COVER" for o in pending):
            continue
        for o in pending:
            cancel_order(s, o.id, account_id=account_id)
        order = place_order(s, OrderRequest("COVER", pos.symbol_id, pos.shares,
                                            position_id=pos.id),
                            account_id=account_id, now=now, allow_replay=True)
        order.trigger = "MARGIN_CALL"
        s.flush()
        notes.append(MARGIN_CALL_NOTE.format(ticker=s.get(Symbol, pos.symbol_id).ticker,
                                             account=name))
    return notes
