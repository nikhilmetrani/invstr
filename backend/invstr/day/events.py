"""The day-trading log: plain-words events, one row each (spec 3.5: nothing is refused silently)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from invstr.models import DayEvent

KINDS = ("BUY", "SELL", "SHORT", "COVER", "SKIP", "LIMIT", "SCAN", "DATA", "INFO")


def log(s: Session, *, at: datetime, kind: str, text: str, account_id: int | None = None,
        strategy_id: int | None = None, symbol_id: int | None = None) -> DayEvent:
    """Add an event at `at` (naive UTC). Flushes."""
    if kind not in KINDS:
        raise ValueError(f"unknown event kind {kind!r}")
    e = DayEvent(ts=at, account_id=account_id, strategy_id=strategy_id, symbol_id=symbol_id,
                 kind=kind, text=text)
    s.add(e)
    s.flush()
    return e
