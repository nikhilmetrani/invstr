from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

from invstr.data.types import Bar, SourceUnavailable, SymbolRef

FX_TICKER = "CAD=X"


def yahoo_symbol(ref: SymbolRef) -> str:
    """Yahoo ticker: share-class separators ("." or IBKR's " ") become "-"; CAD symbols
    get ".V" on the TSX Venture exchange and ".TO" otherwise."""
    t = ref.ticker.strip().replace(".", "-").replace(" ", "-")
    if ref.currency != "CAD":
        return t
    return f"{t}.V" if ref.exchange.upper() == "VENTURE" else f"{t}.TO"


def _history(ticker: str, start: date, end: date):
    import yfinance as yf

    try:
        # yfinance's end is exclusive.
        return yf.Ticker(ticker).history(
            start=start.isoformat(),
            end=(end + timedelta(days=1)).isoformat(),
            auto_adjust=False,
            actions=False,
        )
    except Exception as e:  # network, parsing, rate limit: all mean "unavailable"
        raise SourceUnavailable(f"yahoo: {e}") from e


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else round(f, 4)  # strip float32 noise


class YahooSource:
    name = "yahoo"

    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]:
        df = _history(yahoo_symbol(ref), start, end)
        if df is None or len(df) == 0:
            return []
        out: list[Bar] = []
        for idx, row in df.iterrows():
            d = idx.date() if hasattr(idx, "date") else idx
            vals = [_num(row.get(c)) for c in ("Open", "High", "Low", "Close", "Adj Close")]
            if any(v is None for v in vals) or not (start <= d <= end):
                continue
            vol = _num(row.get("Volume")) or 0.0
            out.append(Bar(d, *vals, int(vol)))
        return out

    def fetch_usd_cad(self, start: date, end: date) -> dict[date, Decimal]:
        df = _history(FX_TICKER, start, end)
        if df is None or len(df) == 0:
            return {}
        out: dict[date, Decimal] = {}
        for idx, row in df.iterrows():
            d = idx.date() if hasattr(idx, "date") else idx
            c = _num(row.get("Close"))
            if c is not None and c > 0 and start <= d <= end:
                out[d] = Decimal(str(round(c, 6)))
        return out
