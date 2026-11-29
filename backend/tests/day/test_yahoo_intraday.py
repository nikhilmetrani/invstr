from datetime import date

import pandas as pd
import pytest

from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.yahoo_intraday import YahooIntraday, parse_history, quotes_to_hits


def frame() -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [
            "2026-11-16 04:00",  # pre-market
            "2026-11-16 09:30",
            "2026-11-16 09:31",
            "2026-11-16 09:32",  # NaN row
            "2026-11-16 15:59",
            "2026-11-16 16:00",  # after close
        ],
        tz="America/New_York",
    )
    nan = float("nan")
    return pd.DataFrame(
        {
            "Open": [1, 10, 11, nan, 12, 13],
            "High": [1, 11, 12, nan, 13, 14],
            "Low": [1, 9, 10, nan, 11, 12],
            "Close": [1, 10.5, 11.5, nan, 12.5, 13.5],
            "Volume": [5, 100, 200, 0, 300, 400],
        },
        index=idx,
    )


def test_parse_history_converts_to_naive_utc_and_filters():
    bars = parse_history(frame(), date(2026, 11, 16))
    assert [b.ts.isoformat() for b in bars] == [
        "2026-11-16T14:30:00",
        "2026-11-16T14:31:00",
        "2026-11-16T20:59:00",
    ]
    assert bars[0].open == 10 and bars[0].volume == 100 and bars[0].ts.tzinfo is None


def test_parse_history_drops_other_days():
    assert parse_history(frame(), date(2026, 11, 17)) == []


def test_scan_ca_unsupported():
    with pytest.raises(SourceUnavailable):
        YahooIntraday().scan("CA", 10)


def test_max_history():
    y = YahooIntraday()
    assert y.max_history_days(1) == 7 and y.max_history_days(5) == 60


def test_old_day_is_unavailable():
    with pytest.raises(SourceUnavailable):
        YahooIntraday().fetch_minutes(SymbolRef("AAPL", "USD"), date(2020, 1, 2))


def test_quotes_to_hits_dedupes_and_filters_price():
    gainers = [
        {"symbol": "AAA", "regularMarketPrice": 12.0, "regularMarketChangePercent": 8.0,
         "regularMarketOpen": 11.0, "regularMarketPreviousClose": 10.0,
         "regularMarketVolume": 3_000_000, "averageDailyVolume3Month": 1_000_000, "exchange": "NMS"},
        {"symbol": "PENNY", "regularMarketPrice": 2.0, "regularMarketChangePercent": 50.0, "exchange": "NMS"},
    ]
    active = [
        {"symbol": "AAA", "regularMarketPrice": 12.0, "exchange": "NMS"},
        {"symbol": "BRK-B", "regularMarketPrice": 400.0, "regularMarketChangePercent": 1.0, "exchange": "NYQ"},
    ]
    hits = quotes_to_hits([("day_gainers", gainers), ("most_actives", active)], 10)
    assert [h.ticker for h in hits] == ["AAA", "BRK B"]
    # the opening gap (open against the previous close), not the change so far
    assert hits[0].gap_pct == 10.0 and hits[1].gap_pct is None
    assert hits[0].rel_volume == 3.0 and hits[0].exchange == "NASDAQ"
    assert hits[0].currency == "USD" and "gainer" in hits[0].reason
    assert len(quotes_to_hits([("x", gainers + active)], 1)) == 1


def test_quotes_to_hits_carry_the_company_name():
    q = [{"symbol": "AAA", "regularMarketPrice": 12.0, "longName": "Alpha Inc.", "shortName": "Alpha"},
         {"symbol": "BBB", "regularMarketPrice": 12.0, "shortName": "Beta"},
         {"symbol": "CCC", "regularMarketPrice": 12.0}]
    assert [h.name for h in quotes_to_hits([("x", q)], 10)] == ["Alpha Inc.", "Beta", ""]


def test_fetch_minutes_days_chunks_and_skips_days_too_old(monkeypatch):
    from datetime import timedelta

    from invstr.data.types import SymbolRef
    from invstr.day.yahoo_intraday import YahooIntraday

    asked = []
    src = YahooIntraday()
    monkeypatch.setattr(src, "_span", lambda ref, days: (asked.append((ref.ticker, list(days))),
                                                         {d: ["bar"] for d in days})[1])
    today = date.today()
    days = [today - timedelta(days=n) for n in (20, 6, 5, 1)]
    refs = [SymbolRef("A", "USD"), SymbolRef("B", "USD")]
    got = src.fetch_minutes_days({r: days for r in refs})
    assert sorted(asked) == [("A", days[1:3]), ("A", days[3:]), ("B", days[1:3]), ("B", days[3:])]
    assert set(got[refs[0]]) == set(days[1:])  # 20 days back is beyond Yahoo's 7


def test_yahoo_down_screens(monkeypatch):
    import sys
    import types
    asked = []
    fake = types.SimpleNamespace(screen=lambda name, count: asked.append(name) or {"quotes": []})
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    YahooIntraday().scan("US", 10, side="DOWN")
    assert asked == ["day_losers", "most_actives"]
