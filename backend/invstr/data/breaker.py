"""Circuit breaker for a data source within one catch-up.

After BREAKER_THRESHOLD consecutive SourceUnavailable results the source is skipped (it
raises SourceUnavailable without being called) for the rest of the catch-up, so a dead
IB Gateway costs a few connect timeouts rather than one per symbol per day.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from invstr.data.types import Bar, BarSource, SourceUnavailable, SymbolRef

BREAKER_THRESHOLD = 3
IBKR = "ibkr"


class Breaker:
    def __init__(self, inner: BarSource, threshold: int = BREAKER_THRESHOLD):
        self.inner = inner
        self.name = inner.name
        self.threshold = threshold
        self.failures = 0
        self.tripped = False

    def _call(self, fn, *args):
        if self.tripped:
            raise SourceUnavailable(f"{self.name}: skipped after {self.threshold} failures")
        try:
            out = fn(*args)
        except SourceUnavailable:
            self.failures += 1
            if self.failures >= self.threshold:
                self.tripped = True
            raise
        self.failures = 0
        return out

    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]:
        return self._call(self.inner.fetch_bars, ref, start, end)

    def fetch_usd_cad(self, start: date, end: date) -> dict[date, Decimal]:
        return self._call(self.inner.fetch_usd_cad, start, end)


def with_ibkr_breaker(sources: list[BarSource]) -> list[BarSource]:
    """Wrap the IBKR source (once) in a Breaker; other sources pass through."""
    return [Breaker(src) if src.name == IBKR and not isinstance(src, Breaker) else src
            for src in sources]


def ibkr_tripped(sources: list[BarSource]) -> bool:
    return any(isinstance(src, Breaker) and src.tripped for src in sources)
