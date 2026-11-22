from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from invstr.data.types import Bar, SourceUnavailable, SymbolRef


class FakeSource:
    """In-memory BarSource. Records every call as (ticker_or_'FX', start, end)."""

    def __init__(
        self,
        name: str,
        bars: dict[str, list[Bar]] | None = None,
        fx: dict[date, Decimal] | None = None,
        down: bool = False,
    ):
        self.name = name
        self.bars = bars or {}
        self.fx = fx or {}
        self.down = down
        self.calls: list[tuple[str, date, date]] = []

    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]:
        self.calls.append((ref.ticker, start, end))
        if self.down:
            raise SourceUnavailable(f"{self.name} is down")
        return [b for b in self.bars.get(ref.ticker, []) if start <= b.date <= end]

    def fetch_usd_cad(self, start: date, end: date) -> dict[date, Decimal]:
        self.calls.append(("FX", start, end))
        if self.down:
            raise SourceUnavailable(f"{self.name} is down")
        return {d: r for d, r in self.fx.items() if start <= d <= end}


def make_bars(
    start: date,
    closes: list[float],
    *,
    adj: list[float] | None = None,
    volume: int = 1000,
    weekdays_only: bool = True,
) -> list[Bar]:
    """One bar per weekday (or per day) from `start`; high/low = close +/- 1."""
    out: list[Bar] = []
    d = start
    i = 0
    while i < len(closes):
        if not weekdays_only or d.weekday() < 5:
            c = closes[i]
            a = adj[i] if adj else c
            out.append(Bar(d, c, c + 1, c - 1, c, a, volume))
            i += 1
        d += timedelta(days=1)
    return out
