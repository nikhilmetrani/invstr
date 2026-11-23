"""Yahoo intraday bars and predefined screens (the stand-in when IBKR can't serve)."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Literal

from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.data.yahoo import _SEARCH_EXCHANGES, yahoo_symbol
from invstr.day.data import MinuteBar, ScanHit, in_regular_hours, local_date

MIN_PRICE = 5.0
_HISTORY_DAYS = {1: 7, 5: 60}
_SCREENS = (("day_gainers", "Yahoo day gainer"), ("most_actives", "Yahoo most active"))


def _finite(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def parse_history(df, day: date) -> list[MinuteBar]:
    """yfinance intraday frame -> regular-hours bars of `day`, naive UTC; NaN rows dropped."""
    out: list[MinuteBar] = []
    for idx, row in df.iterrows():
        ts = idx.tz_convert("UTC").tz_localize(None) if idx.tzinfo else idx
        ts = ts.to_pydatetime().replace(second=0, microsecond=0)
        vals = [_finite(row.get(c)) for c in ("Open", "High", "Low", "Close")]
        if any(v is None for v in vals) or not in_regular_hours(ts) or local_date(ts) != day:
            continue
        vol = _finite(row.get("Volume")) or 0.0
        out.append(MinuteBar(ts, *vals, int(vol)))
    return out


def _gap(q: dict) -> float | None:
    """The opening gap %: the day's open against the previous close; None when either is
    missing (the change so far is not a gap)."""
    open_, prev = _finite(q.get("regularMarketOpen")), _finite(q.get("regularMarketPreviousClose"))
    if open_ is None or not prev:
        return None
    return round((open_ - prev) / prev * 100, 2)


def quotes_to_hits(screens: list[tuple[str, list[dict]]], limit: int) -> list[ScanHit]:
    """Screener quotes -> deduped hits in screen order, price >= $5. `screens` is (reason, quotes)."""
    seen: set[str] = set()
    out: list[ScanHit] = []
    for reason, quotes in screens:
        for q in quotes:
            sym = q.get("symbol")
            price = _finite(q.get("regularMarketPrice"))
            if not sym or sym in seen or price is None or price < MIN_PRICE:
                continue
            seen.add(sym)
            _, exchange = _SEARCH_EXCHANGES.get(q.get("exchange") or "", ("USD", ""))
            vol, avg = _finite(q.get("regularMarketVolume")), _finite(q.get("averageDailyVolume3Month"))
            out.append(ScanHit(
                ticker=sym.replace("-", " "),
                currency="USD",
                exchange=exchange,
                gap_pct=_gap(q),
                rel_volume=round(vol / avg, 2) if vol is not None and avg else None,
                reason=reason,
            ))
    return out[:limit]


class YahooIntraday:
    name = "yahoo"

    def max_history_days(self, bar_minutes: int) -> int:
        return _HISTORY_DAYS[bar_minutes]

    def fetch_minutes(self, ref: SymbolRef, day: date, bar_minutes: int = 1) -> list[MinuteBar]:
        import yfinance as yf

        if bar_minutes not in _HISTORY_DAYS:
            raise SourceUnavailable(f"yahoo: unsupported bar size {bar_minutes}")
        if (date.today() - day).days > self.max_history_days(bar_minutes):
            raise SourceUnavailable(f"yahoo: {day} is too far back for {bar_minutes}-minute bars")
        try:
            # a day either side: Yahoo's dates are exchange-local and end is exclusive
            df = yf.Ticker(yahoo_symbol(ref)).history(
                start=(day - timedelta(days=1)).isoformat(),
                end=(day + timedelta(days=2)).isoformat(),
                interval=f"{bar_minutes}m",
                auto_adjust=False,
                actions=False,
                prepost=False,
            )
        except Exception as e:  # network, parsing, rate limit
            raise SourceUnavailable(f"yahoo: {e}") from e
        if df is None or len(df) == 0:
            return []
        return parse_history(df, day)

    def scan(self, market: Literal["US", "CA"], limit: int) -> list[ScanHit]:
        if market != "US":
            raise SourceUnavailable("yahoo: no scanner for Canadian stocks")
        import yfinance as yf

        screens: list[tuple[str, list[dict]]] = []
        try:
            for name, reason in _SCREENS:
                res = yf.screen(name, count=max(limit, 25))
                screens.append((reason, (res or {}).get("quotes") or []))
        except Exception as e:
            raise SourceUnavailable(f"yahoo: {e}") from e
        return quotes_to_hits(screens, limit)
