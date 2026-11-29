from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    MinuteBar,
    fetch_with_fallback,
    load_minutes,
    resample,
    store_minutes,
)
from invstr.models import Symbol

TORONTO = ZoneInfo("America/Toronto")
UTC = ZoneInfo("UTC")


def utc_naive(h: int, m: int, day: date = date(2026, 11, 16)) -> datetime:
    """A Toronto wall-clock time on `day` as naive UTC."""
    return datetime(day.year, day.month, day.day, h, m, tzinfo=TORONTO).astimezone(UTC).replace(tzinfo=None)


def bar(h, m, o, hi, lo, c, v=100) -> MinuteBar:
    return MinuteBar(utc_naive(h, m), o, hi, lo, c, v)


@pytest.fixture
def aapl(s):
    sym = Symbol(ticker="AAPL", exchange="NASDAQ", currency="USD")
    s.add(sym)
    s.commit()
    return sym


def test_store_upserts_by_symbol_and_ts(s, aapl):
    store_minutes(s, aapl.id, [bar(9, 30, 1, 2, 0.5, 1.5)], "yahoo")
    store_minutes(s, aapl.id, [bar(9, 30, 1, 3, 0.5, 2.5, 200), bar(9, 31, 2, 2, 2, 2)], "yahoo")
    s.commit()
    df = load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0))
    assert len(df) == 2
    assert df.iloc[0]["high"] == 3 and df.iloc[0]["volume"] == 200
    assert list(df.columns) == ["open", "high", "low", "close", "volume", "source"]


def test_yahoo_never_overwrites_ibkr(s, aapl):
    store_minutes(s, aapl.id, [bar(9, 30, 1, 2, 0.5, 1.5)], "ibkr")
    store_minutes(s, aapl.id, [bar(9, 30, 9, 9, 9, 9), bar(9, 31, 2, 2, 2, 2)], "yahoo")
    s.commit()
    df = load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0))
    assert df.iloc[0]["close"] == 1.5 and df.iloc[0]["source"] == "ibkr"
    assert df.iloc[1]["source"] == "yahoo"
    # ibkr does overwrite yahoo
    store_minutes(s, aapl.id, [bar(9, 31, 5, 5, 5, 5)], "ibkr")
    s.commit()
    df = load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0))
    assert df.iloc[1]["close"] == 5 and df.iloc[1]["source"] == "ibkr"


def test_load_empty(s, aapl):
    df = load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0))
    assert df.empty and list(df.columns) == ["open", "high", "low", "close", "volume", "source"]


def test_resample_five_minutes_aligned_to_open(s, aapl):
    bars = [bar(9, 30 + i, 10 + i, 11 + i, 9 + i, 10.5 + i, 100) for i in range(10)]
    bars.append(bar(9, 29, 1, 1, 1, 1))  # not part of any 9:30 bucket... would sit in 9:25
    store_minutes(s, aapl.id, bars[:5], "ibkr")
    store_minutes(s, aapl.id, bars[5:], "yahoo")
    s.commit()
    df = resample(load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0)), 5)
    assert list(df.index) == [utc_naive(9, 25), utc_naive(9, 30), utc_naive(9, 35)]
    first = df.loc[utc_naive(9, 30)]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10, 15, 9, 14.5, 500)
    assert first.source == "ibkr"
    second = df.loc[utc_naive(9, 35)]
    assert second.open == 15 and second.close == 19.5 and second.source == "yahoo"


def test_resample_mixed_sources_is_yahoo(s, aapl):
    store_minutes(s, aapl.id, [bar(9, 30, 1, 1, 1, 1)], "ibkr")
    store_minutes(s, aapl.id, [bar(9, 31, 1, 1, 1, 1)], "yahoo")
    s.commit()
    df = resample(load_minutes(s, aapl.id, utc_naive(9, 0), utc_naive(10, 0)), 5)
    assert df.iloc[0]["source"] == "yahoo"


class FakeIntraday:
    def __init__(self, name, bars=None, down=False):
        self.name, self._bars, self._down = name, bars or [], down

    def fetch_minutes(self, ref, day, bar_minutes=1):
        if self._down:
            raise SourceUnavailable(f"{self.name} down")
        return self._bars

    def scan(self, market, limit, side="UP"):
        raise SourceUnavailable("no")

    def max_history_days(self, bar_minutes):
        return 7


REF = SymbolRef("AAPL", "USD", "NASDAQ")


def test_fallback_returns_yahoo_when_ibkr_unavailable():
    got = [bar(9, 30, 1, 1, 1, 1)]
    bars, name = fetch_with_fallback(
        [FakeIntraday("ibkr", down=True), FakeIntraday("yahoo", got)], REF, date(2026, 11, 16), 1
    )
    assert name == "yahoo" and bars == got


def test_fallback_skips_empty_and_raises_when_none():
    got = [bar(9, 30, 1, 1, 1, 1)]
    _bars, name = fetch_with_fallback(
        [FakeIntraday("ibkr", []), FakeIntraday("yahoo", got)], REF, date(2026, 11, 16), 1
    )
    assert name == "yahoo"
    with pytest.raises(SourceUnavailable):
        fetch_with_fallback([FakeIntraday("ibkr", down=True)], REF, date(2026, 11, 16), 1)


def test_intraday_sources_client_ids():
    from invstr.config import Config
    from invstr.day.data import intraday_sources, replay_sources

    cfg = Config(data_sources=["ibkr", "yahoo"], ib_client_id=17)
    assert [(x.name, getattr(x, "client_id", None)) for x in intraday_sources(cfg)] == [("ibkr", 21), ("yahoo", None)]
    assert replay_sources(cfg)[0].client_id == 22
    assert [x.name for x in intraday_sources(Config(data_sources=["yahoo"]))] == ["yahoo"]


def test_store_minutes_keeps_the_last_of_duplicate_minutes_in_one_batch(s):
    from sqlalchemy import select

    from invstr.models import IntradayBar

    sym = Symbol(ticker="DUP", currency="USD", exchange="", name="")
    s.add(sym)
    s.flush()
    ts = datetime(2026, 11, 23, 15, 0)
    store_minutes(s, sym.id, [MinuteBar(ts, 1, 1, 1, 1, 10), MinuteBar(ts, 2, 2, 2, 2, 20)],
                  "yahoo")
    rows = s.scalars(select(IntradayBar).where(IntradayBar.symbol_id == sym.id)).all()
    assert [(r.close, r.volume) for r in rows] == [(2, 20)]


def test_day_chunks_group_days_within_the_span():
    from invstr.day.data import day_chunks

    d = [date(2026, 11, x) for x in (20, 16, 17, 23, 24, 30)]
    assert day_chunks(d, 7) == [[date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 20)],
                                [date(2026, 11, 23), date(2026, 11, 24)], [date(2026, 11, 30)]]
    assert day_chunks([], 7) == []


def test_fetch_minute_days_takes_each_day_from_the_first_source_with_it():
    from invstr.day.data import fetch_minute_days

    d1, d2 = date(2026, 11, 16), date(2026, 11, 17)
    ref = SymbolRef("AAPL", "USD")

    class Many:
        name = "ibkr"

        def fetch_minutes_days(self, wants):
            return {r: {d1: [bar(9, 30, 1, 1, 1, 1)], d2: []} for r in wants}

    class Single:
        name = "yahoo"

        def __init__(self):
            self.asked = []

        def fetch_minutes(self, r, d, bar_minutes=1):
            self.asked.append(d)
            return [bar(9, 30, 2, 2, 2, 2)]

    class Down:
        name = "ibkr"

        def fetch_minutes_days(self, wants):
            raise SourceUnavailable("ibkr: refused")

    single = Single()
    got = fetch_minute_days([Down(), Many(), single], {ref: [d1, d2]})
    assert {d: src for d, (_, src) in got[ref].items()} == {d1: "ibkr", d2: "yahoo"}
    assert single.asked == [d2]
