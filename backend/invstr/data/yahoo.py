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


# Yahoo exchange code -> (currency, IBKR-style primary exchange). Anything else is skipped:
# the app covers US and Canadian listings only.
_SEARCH_EXCHANGES = {
    "NMS": ("USD", "NASDAQ"), "NGM": ("USD", "NASDAQ"), "NCM": ("USD", "NASDAQ"),
    "NYQ": ("USD", "NYSE"), "ASE": ("USD", "AMEX"), "PCX": ("USD", "ARCA"),
    "BTS": ("USD", "BATS"), "TOR": ("CAD", "TSE"), "VAN": ("CAD", "VENTURE"),
}
_SEARCH_TYPES = {"EQUITY", "ETF"}  # IBKR files both under STK


def refs_from_quotes(quotes: list[dict]) -> list[SymbolRef]:
    """Yahoo search results -> SymbolRefs in IBKR ticker form, the inverse of yahoo_symbol:
    US class shares use a space ("BRK B"), Canadian ones a dot ("RCI.B")."""
    out: list[SymbolRef] = []
    for q in quotes:
        sym, kind = q.get("symbol"), q.get("quoteType")
        market = _SEARCH_EXCHANGES.get(q.get("exchange") or "")
        if not sym or kind not in _SEARCH_TYPES or market is None:
            continue
        currency, exchange = market
        if currency == "CAD":
            ticker = sym.rsplit(".", 1)[0].replace("-", ".")
        else:
            ticker = sym.replace("-", " ")
        out.append(SymbolRef(ticker, currency, exchange))
    return out


def search_symbols(q: str) -> list[SymbolRef]:
    """Symbol search through Yahoo, used when IBKR is not a configured data source."""
    import yfinance as yf

    try:
        quotes = yf.Search(q, max_results=20, news_count=0).quotes
    except Exception as e:  # network, parsing, rate limit
        raise SourceUnavailable(f"yahoo: {e}") from e
    return refs_from_quotes(quotes or [])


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
