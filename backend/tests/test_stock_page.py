from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd

from invstr import indicators
from invstr.calendar import TORONTO
from invstr.day.data import MinuteBar
from invstr.models import Account, Bar, Position, Trade
from invstr.services import stock_page
from tests.paper.helpers import symbol

TODAY = date(2026, 11, 25)  # a Wednesday
NOW = datetime(2026, 11, 25, 18, 0, tzinfo=UTC)
NIGHT = datetime(2026, 11, 26, 3, 0, tzinfo=UTC)  # 22:00 ET: no optimistic 1D


def series(s, sym, n, *, end=TODAY, close=lambda i: 100.0 + i, adj=None, volume=lambda i: 1000 + i):
    for i in range(n):
        d = end - timedelta(days=n - 1 - i)
        c = close(i)
        s.add(Bar(symbol_id=sym.id, date=d, open=c, high=c + 2, low=c - 2, close=c,
                  adj_close=c if adj is None else adj(i), volume=volume(i), source="t"))
    s.flush()


def test_adjusted_ohlc(s):
    x = symbol(s, "AAA", "USD")
    s.add(Bar(symbol_id=x.id, date=TODAY, open=100, high=110, low=90, close=100, adj_close=50,
              volume=7, source="t"))
    s.flush()
    b = stock_page.bars_for(s, x.id, "1W", NOW)["bars"][0]
    assert (b["open"], b["high"], b["low"], b["close"], b["volume"]) == (
        "50.0000", "55.0000", "45.0000", "50.0000", 7)


def test_ranges_available(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 300)
    out = stock_page.bars_for(s, x.id, "1M", NIGHT)
    assert out["available"] == ["1W", "1M", "3M", "ALL"]
    assert len(out["bars"]) == 32  # 31 days back, inclusive


def test_key_numbers(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 400, close=lambda i: 100 + (i % 37) + i * 0.1)
    k = stock_page.key_numbers(s, x.id, TODAY)
    bars = s.query(Bar).order_by(Bar.date).all()
    adj = pd.Series([b.adj_close for b in bars])
    year = [b for b in bars if b.date > TODAY - timedelta(days=365)]
    assert k["low_52w"] == str(Decimal(str(min(b.low for b in year))).quantize(Decimal("0.0001")))
    assert k["high_52w"] == str(Decimal(str(max(b.high for b in year))).quantize(Decimal("0.0001")))
    assert 0 <= k["pos_52w"] <= 1
    assert k["avg_volume_20"] == round(sum(b.volume for b in bars[-20:]) / 20)
    assert k["volume_ratio"] == round(bars[-1].volume / (sum(b.volume for b in bars[-20:]) / 20), 2)
    assert Decimal(k["sma50"]) == Decimal(str(round(indicators.sma(adj, 50).iloc[-1], 4)))
    assert k["rsi14"] == round(indicators.rsi(adj, 14).iloc[-1], 2)
    assert k["volatility20"] == round(indicators.volatility(adj, 20).iloc[-1], 2)
    assert k["prev_close"] == str(Decimal(str(bars[-2].close)).quantize(Decimal("0.0001")))
    assert k["above_sma50"] == bool(adj.iloc[-1] > indicators.sma(adj, 50).iloc[-1])
    assert k["volume"] == bars[-1].volume


def test_key_numbers_short_history(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 10)
    k = stock_page.key_numbers(s, x.id, TODAY)
    assert k["sma200"] is None and k["low_52w"] is None and k["pos_52w"] is None
    assert k["avg_volume_20"] is None and k["above_sma200"] is None
    assert k["open"] is not None and k["volume"] is not None


def _trade(s, x, acct_id, side="BUY"):
    p = Position(account_id=acct_id, symbol_id=x.id, shares=Decimal(12), avg_cost=Decimal("118.4"),
                 opened_on=TODAY, status="OPEN")
    s.add(p)
    s.flush()
    s.add(Trade(position_id=p.id, side=side, shares=Decimal("12.0000"), price=Decimal("118.4000"),
                currency=x.currency, fill_date=TODAY - timedelta(days=2), reason="MANUAL"))
    s.flush()


def test_marks_exclude_replay(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 30)
    s.add(Account(name="Replay", kind="REPLAY"))
    s.flush()
    rid = s.query(Account).filter_by(name="Replay").one().id
    s.add(Account(name="Main"))
    s.flush()
    aid = s.query(Account).filter_by(name="Main").one().id
    _trade(s, x, aid)
    _trade(s, x, rid)
    marks = stock_page.bars_for(s, x.id, "1M", NOW)["marks"]
    assert len(marks) == 1 and marks[0]["kind"] == "up"
    assert marks[0]["label"].startswith("Buy 12 sh at US$118.40 · ")


def test_1d_sessions(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 5)

    def at(h, m):
        return datetime(2026, 11, 25, h, m, tzinfo=TORONTO).astimezone(UTC).replace(tzinfo=None)

    fake = [MinuteBar(at(8, 0), 1, 1, 1, 1, 5), MinuteBar(at(10, 0), 2, 2, 2, 2, 5),
            MinuteBar(at(17, 0), 3, 3, 3, 3, 5)]
    stock_page.set_minute_fetcher(lambda sym, day: fake)
    out = stock_page.bars_for(s, x.id, "1D", NOW)
    assert [b["session"] for b in out["bars"]] == ["PRE", "REGULAR", "POST"]
    assert "1D" in out["available"]


def test_1d_absent_without_minutes(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 5)
    assert "1D" not in stock_page.bars_for(s, x.id, "1W", NIGHT)["available"]


def test_non_1d_range_never_fetches_minutes(s):
    x = symbol(s, "AAA", "USD")
    series(s, x, 40)
    calls = []
    stock_page.set_minute_fetcher(lambda sym, day: calls.append(1) or [])
    out = stock_page.bars_for(s, x.id, "1M", NOW)
    assert calls == [] and "1D" in out["available"]  # optimistic on a session day
    out = stock_page.bars_for(s, x.id, "1D", NOW)
    assert calls == [1] and out["bars"] == [] and "1D" not in out["available"]
