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


def slug_for(ticker: str, currency: str, exchange: str = "") -> str:
    """Stock page URL slug: the Yahoo symbol (BRK B -> BRK-B, CTC.A -> CTC-A.TO)."""
    return yahoo_symbol(SymbolRef(ticker, currency, exchange))


def slug_candidates(slug: str) -> list[tuple[str, str, str | None]]:
    """(ticker, currency, exchange or None for any) a slug can stand for, most likely first.
    The reverse of yahoo_symbol: ".TO"/".V" are CAD (share classes "." in IBKR form), a bare
    symbol is USD (share classes " ", or "." as some feeds store them)."""
    s = slug.strip().upper()
    if not s:
        return []
    for suffix, exchange in ((".TO", None), (".V", "VENTURE")):
        if s.endswith(suffix) and len(s) > len(suffix):
            base = s[: -len(suffix)]
            return [(base.replace("-", "."), "CAD", exchange), (base.replace("-", " "), "CAD", exchange)]
    if "." in s or "=" in s or "^" in s:
        return []
    return [(s.replace("-", " "), "USD", None), (s.replace("-", "."), "USD", None), (s, "USD", None)]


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


DailyRow = tuple[date, float, float, int]  # (date, open, close, volume)


def _daily_rows(df) -> list[DailyRow]:
    out: list[DailyRow] = []
    for idx, row in df.iterrows():
        o, c, v = _num(row.get("Open")), _num(row.get("Close")), _num(row.get("Volume"))
        if o is None or c is None:
            continue
        out.append((idx.date() if hasattr(idx, "date") else idx, o, c, int(v or 0)))
    return out


def _bars(df, start: date, end: date) -> list[Bar]:
    out: list[Bar] = []
    for idx, row in df.iterrows():
        d = idx.date() if hasattr(idx, "date") else idx
        vals = [_num(row.get(c)) for c in ("Open", "High", "Low", "Close", "Adj Close")]
        if any(v is None for v in vals) or not (start <= d <= end):
            continue
        out.append(Bar(d, *vals, int(_num(row.get("Volume")) or 0)))
    return out


class YahooSource:
    name = "yahoo"

    def fetch_daily_many(self, refs: list[SymbolRef], start: date, end: date
                         ) -> dict[SymbolRef, list[DailyRow]]:
        """Unadjusted daily open, close and volume of many stocks in one batch download
        (rows with no price dropped; stocks Yahoo lacks are left out)."""
        import yfinance as yf

        if not refs:
            return {}
        tickers = {yahoo_symbol(r): r for r in refs}
        try:
            df = yf.download(list(tickers), start=start.isoformat(),
                             end=(end + timedelta(days=1)).isoformat(), interval="1d",
                             auto_adjust=False, actions=False, group_by="ticker",
                             threads=True, progress=False)
        except Exception as e:  # network, parsing, rate limit
            raise SourceUnavailable(f"yahoo: {e}") from e
        if df is None or len(df) == 0:
            return {}
        out: dict[SymbolRef, list[DailyRow]] = {}
        level0 = set(df.columns.get_level_values(0)) if df.columns.nlevels > 1 else set()
        for ticker, ref in tickers.items():
            if df.columns.nlevels > 1:
                if ticker not in level0:
                    continue
                sub = df[ticker]
            else:
                sub = df
            rows = [r for r in _daily_rows(sub) if start <= r[0] <= end]
            if rows:
                out[ref] = rows
        return out

    def fetch_bars_many(self, refs: list[SymbolRef], start: date, end: date
                        ) -> dict[SymbolRef, list[Bar]]:
        """Full daily bars (with adjusted close) of many stocks in one batch download; rows
        with no price are dropped and stocks Yahoo lacks are left out."""
        import yfinance as yf

        if not refs:
            return {}
        tickers = {yahoo_symbol(r): r for r in refs}
        try:
            df = yf.download(list(tickers), start=start.isoformat(),
                             end=(end + timedelta(days=1)).isoformat(), interval="1d",
                             auto_adjust=False, actions=False, group_by="ticker",
                             threads=True, progress=False)
        except Exception as e:  # network, parsing, rate limit
            raise SourceUnavailable(f"yahoo: {e}") from e
        if df is None or len(df) == 0:
            return {}
        multi = df.columns.nlevels > 1
        level0 = set(df.columns.get_level_values(0)) if multi else set()
        out: dict[SymbolRef, list[Bar]] = {}
        for ticker, ref in tickers.items():
            if multi and ticker not in level0:
                continue
            bars = _bars(df[ticker] if multi else df, start, end)
            if bars:
                out[ref] = bars
        return out

    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]:
        df = _history(yahoo_symbol(ref), start, end)
        if df is None or len(df) == 0:
            return []
        return _bars(df, start, end)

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
