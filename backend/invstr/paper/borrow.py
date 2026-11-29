"""Borrow fees on open shorts, charged at each close for the nights until the next session."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.calendar import next_session_day
from invstr.data.store import bar_on
from invstr.direction import SHORT
from invstr.models import CashEntry, Symbol
from invstr.money import cash, px
from invstr.paper.positions import open_positions


def fee_nights(currency: str, d: date) -> int:
    """Nights from the close of `d` to the market's next session (3 over a weekend)."""
    return (next_session_day(currency, d) - d).days


def charge(s: Session, pos, *, on: date, price: Decimal, fee_pct: Decimal) -> CashEntry | None:
    """Book the borrow fee of a short at the close of `on`: shares x price x yearly % / 365
    per night until the next session. Nothing when it rounds to 0. Never refused (the
    balance may go negative). Only flushes."""
    currency = s.get(Symbol, pos.symbol_id).currency
    n = fee_nights(currency, on)
    amount = cash(pos.shares * price * fee_pct / 100 / 365 * n)
    if amount == 0:
        return None
    entry = CashEntry(account_id=pos.account_id, date=on, currency=currency, amount=-amount,
                      kind="BORROW_FEE", position_id=pos.id,
                      note=f"{n} night" if n == 1 else f"{n} nights")
    s.add(entry)
    s.flush()
    return entry


def charged_on(s: Session, pos, d: date) -> bool:
    """Whether the short's borrow fee was already booked on `d`."""
    return s.scalar(select(CashEntry.id).where(
        CashEntry.account_id == pos.account_id, CashEntry.position_id == pos.id,
        CashEntry.kind == "BORROW_FEE", CashEntry.date == d).limit(1)) is not None


def charge_borrow_fees(s: Session, d: date, *, account_id: int,
                       skip_symbols: frozenset[int] | set[int] = frozenset()) -> None:
    """Charge every OPEN short of the account held on `d` with a bar on `d`, at its close.
    A short already charged on `d` (a PARTIAL day run again) and symbols in `skip_symbols`
    (price history changed unexplained) are skipped. Only flushes."""
    fee_pct = account_settings(s, account_id).borrow_fee_pct
    for pos in open_positions(s, account_id=account_id):
        if pos.direction != SHORT or pos.opened_on > d or pos.symbol_id in skip_symbols:
            continue
        b = bar_on(s, pos.symbol_id, d)
        if b is None or charged_on(s, pos, d):
            continue
        charge(s, pos, on=d, price=px(b.close), fee_pct=fee_pct)
