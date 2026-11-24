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
