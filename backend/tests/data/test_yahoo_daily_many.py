from datetime import date

import pandas as pd

from invstr.data.types import SymbolRef
from invstr.data.yahoo import YahooSource


def test_fetch_daily_many_reads_one_batch_and_drops_empty_rows(monkeypatch):
    import yfinance as yf

    idx = pd.to_datetime(["2026-11-19", "2026-11-20", "2026-11-23"])
    cols = pd.MultiIndex.from_product([["NVDA", "RY.TO", "GONE"], ["Open", "Close", "Volume"]])
    data = [[150, 146, 300, 100, 101, 10, None, None, None],
            [143, 125, 600, 101, 102, 20, None, None, None],
            [167, None, 700, 102, 103, 30, None, None, None]]  # today's close not in yet
    calls = []

    def download(tickers, **kw):
        calls.append(list(tickers))
        return pd.DataFrame(data, index=idx, columns=cols)

    monkeypatch.setattr(yf, "download", download)
    refs = [SymbolRef("NVDA", "USD"), SymbolRef("RY", "CAD"), SymbolRef("GONE", "USD")]
    got = YahooSource().fetch_daily_many(refs, date(2026, 11, 19), date(2026, 11, 23))
    assert calls == [["NVDA", "RY.TO", "GONE"]]
    assert got[refs[0]] == [(date(2026, 11, 19), 150, 146, 300), (date(2026, 11, 20), 143, 125, 600)]
    assert len(got[refs[1]]) == 3 and refs[2] not in got


def test_fetch_bars_many_reads_full_bars_in_one_batch(monkeypatch):
    import yfinance as yf

    idx = pd.to_datetime(["2026-11-19", "2026-11-20", "2026-11-23"])
    fields = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
    cols = pd.MultiIndex.from_product([["NVDA", "GONE"], fields])
    nan = [None] * 6
    data = [[10, 12, 9, 11, 10.5, 300, *nan],
            [11, 13, 10, 12, 11.5, 400, *nan],
            [12, 14, 11, None, None, 500, *nan]]  # today's close not in yet
    calls, kws = [], []

    def download(tickers, **kw):
        calls.append(list(tickers))
        kws.append(kw)
        return pd.DataFrame(data, index=idx, columns=cols)

    monkeypatch.setattr(yf, "download", download)
    refs = [SymbolRef("NVDA", "USD"), SymbolRef("GONE", "USD")]
    got = YahooSource().fetch_bars_many(refs, date(2026, 11, 19), date(2026, 11, 23))
    assert calls == [["NVDA", "GONE"]]
    assert kws[0]["auto_adjust"] is False and kws[0]["group_by"] == "ticker"
    bars = got[refs[0]]
    assert [(b.date, b.high, b.low, b.adj_close, b.volume) for b in bars] == [
        (date(2026, 11, 19), 12, 9, 10.5, 300), (date(2026, 11, 20), 13, 10, 11.5, 400)]
    assert refs[1] not in got


def test_fetch_bars_many_raises_when_the_download_fails(monkeypatch):
    import pytest
    import yfinance as yf

    from invstr.data.types import SourceUnavailable

    def boom(tickers, **kw):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(yf, "download", boom)
    with pytest.raises(SourceUnavailable):
        YahooSource().fetch_bars_many([SymbolRef("A", "USD")], date(2026, 1, 1), date(2026, 1, 2))
