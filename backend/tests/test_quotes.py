"""Live quotes: the price rules, the on-demand cache, the endpoint, picks and the preview."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from invstr.calendar import TORONTO
from invstr.day.data import MinuteBar, store_minutes
from invstr.models import Bar, Symbol
from invstr.services import quotes
from tests.api.test_api import db, make_client
from tests.day.test_orders import utc

MON = date(2026, 11, 23)
FRI = date(2026, 11, 20)
THU = date(2026, 11, 19)


def at(day, hh, mm=0):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=TORONTO)


def sym(s, ticker="AAA", ccy="USD"):
    x = Symbol(ticker=ticker, currency=ccy, exchange="", name=ticker)
    s.add(x)
    s.flush()
    return x


def bar(s, x, day, close):
    s.add(Bar(symbol_id=x.id, date=day, open=1, high=1, low=1, close=close, adj_close=close - 1,
              volume=1, source="t"))


def test_minute_price_today_with_change(s):
    x = sym(s)
    bar(s, x, THU, 90.0)
    bar(s, x, FRI, 100.0)
    store_minutes(s, x.id, [MinuteBar(utc("9:40", MON), 1, 1, 1, 105.0, 1),
                            MinuteBar(utc("9:45", MON), 1, 1, 1, 107.5, 1)], "ibkr")
    q = quotes.quote(s, x.id, at(MON, 10, 0))
    assert q["price"] == "107.5000" and q["price_kind"] == "minute"
    assert q["price_at"].startswith("2026-11-23T14:45:00")
    assert q["prev_close"] == "100.0000" and q["change_pct"] == 7.5
    assert q["market_open"] is True and q["currency"] == "USD"


def test_close_before_the_open_uses_the_day_before_as_prev(s):
    x = sym(s)
    bar(s, x, THU, 90.0)
    bar(s, x, FRI, 99.0)
    q = quotes.quote(s, x.id, at(MON, 8, 0))
    assert q["price"] == "99.0000" and q["price_kind"] == "close" and q["price_at"] is None
    assert q["prev_close"] == "90.0000" and q["change_pct"] == 10.0
    assert q["market_open"] is False


def test_after_the_close_the_last_minute_shows_as_the_close(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    store_minutes(s, x.id, [MinuteBar(utc("15:59", MON), 1, 1, 1, 98.0, 1)], "ibkr")
    q = quotes.quote(s, x.id, at(MON, 17, 0))
    assert q["price"] == "98.0000" and q["change_pct"] == -2.0 and q["market_open"] is False
    assert q["price_kind"] == "close" and q["price_at"] is None


def test_after_the_close_the_days_daily_close_wins(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    bar(s, x, MON, 97.0)
    store_minutes(s, x.id, [MinuteBar(utc("15:44", MON), 1, 1, 1, 98.0, 1)], "ibkr")
    q = quotes.quote(s, x.id, at(MON, 17, 0))
    assert q["price"] == "97.0000" and q["price_kind"] == "close" and q["prev_close"] == "100.0000"


def test_batches_show_closes_outside_hours_and_for_past_days(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    store_minutes(s, x.id, [MinuteBar(utc("15:59", MON), 1, 1, 1, 98.0, 1)], "ibkr")
    assert quotes.quotes_for(s, [x.id], at(MON, 17, 0))[x.id]["price_kind"] == "close"
    past = quotes.stored_quotes(s, [x.id], MON, at(date(2026, 11, 24), 11, 0))[x.id]
    assert past["price_kind"] == "close" and past["price"] == "98.0000"
    live = quotes.stored_quotes(s, [x.id], MON, at(MON, 15, 59))[x.id]
    assert live["price_kind"] == "minute"


def test_no_bars_gives_nones(s):
    x = sym(s)
    q = quotes.quote(s, x.id, at(MON, 11, 0), fetch=False)
    assert q["price"] is None and q["price_kind"] is None and q["change_pct"] is None
    assert q["prev_close"] is None


def test_holiday_is_closed_and_not_fetched(s):
    thanksgiving = date(2026, 11, 26)  # US closed, Canada open
    x = sym(s)
    calls = []
    quotes.set_fetcher(lambda sy, d: calls.append(d) or [])
    bar(s, x, date(2026, 11, 25), 10.0)
    q = quotes.quote(s, x.id, at(thanksgiving, 11, 0))
    assert q["market_open"] is False and q["price_kind"] == "close" and calls == []


def test_unknown_symbol(s):
    with pytest.raises(LookupError):
        quotes.quote(s, 999, at(MON, 11, 0))


def test_on_demand_fetch_is_cached_for_a_minute_and_never_stored(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    calls = []
    clock = [1000.0]
    quotes._clock = lambda: clock[0]
    try:
        def fetch(sy, d):
            calls.append(d)
            return [MinuteBar(utc("9:50", MON), 1, 1, 1, 102.0, 1), MinuteBar(utc("9:51", MON), 1, 1, 1, 103.0, 1)]
        quotes.set_fetcher(fetch)
        q = quotes.quote(s, x.id, at(MON, 10, 0))
        assert q["price"] == "103.0000" and q["price_kind"] == "minute" and q["change_pct"] == 3.0
        quotes.quote(s, x.id, at(MON, 10, 0))
        assert len(calls) == 1
        # fetch=False reuses the fresh cache and never requests
        assert quotes.quote(s, x.id, at(MON, 10, 0), fetch=False)["price"] == "103.0000"
        clock[0] += 61  # stale for a fetch, still fine for a no-fetch read (the preview)
        assert quotes.quote(s, x.id, at(MON, 10, 1), fetch=False)["price"] == "103.0000"
        clock[0] += 61
        assert quotes.quote(s, x.id, at(MON, 10, 2), fetch=False)["price_kind"] == "close"
        quotes.quote(s, x.id, at(MON, 10, 2))
        assert len(calls) == 2
        from sqlalchemy import func, select

        from invstr.models import IntradayBar
        assert s.scalar(select(func.count()).select_from(IntradayBar)) == 0
    finally:
        import time
        quotes._clock = time.monotonic


def test_failed_fetch_falls_back_to_the_close_and_is_cached(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    calls = []

    def boom(sy, d):
        calls.append(1)
        raise RuntimeError("down")
    quotes.set_fetcher(boom)
    q = quotes.quote(s, x.id, at(MON, 10, 0))
    assert q["price_kind"] == "close" and q["price"] == "100.0000" and q["market_open"] is True
    quotes.quote(s, x.id, at(MON, 10, 0))
    assert len(calls) == 1


def test_no_fetch_when_the_market_is_closed(s):
    x = sym(s)
    calls = []
    quotes.set_fetcher(lambda sy, d: calls.append(1) or [])
    quotes.quote(s, x.id, at(MON, 17, 0))
    assert calls == []


def test_quotes_for_batches_stored_data(s):
    a, b = sym(s, "AAA"), sym(s, "BBB")
    bar(s, a, FRI, 100.0)
    bar(s, b, FRI, 50.0)
    store_minutes(s, a.id, [MinuteBar(utc("9:40", MON), 1, 1, 1, 110.0, 1)], "ibkr")
    out = quotes.quotes_for(s, [a.id, b.id], at(MON, 10, 0))
    assert out[a.id]["change_pct"] == 10.0 and out[b.id]["price_kind"] == "close"


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path, now=at(MON, 11, 0)) as c:
        yield c


def test_endpoint_and_404(client):
    with db(client) as s:
        x = sym(s)
        bar(s, x, FRI, 20.0)
        store_minutes(s, x.id, [MinuteBar(utc("10:55", MON), 1, 1, 1, 21.0, 1)], "ibkr")
        s.commit()
        sid = x.id
    r = client.get(f"/api/symbols/{sid}/quote")
    assert r.status_code == 200 and r.json()["change_pct"] == 5.0
    assert client.get("/api/symbols/9999/quote").status_code == 404


def test_preview_prices_market_from_the_minute_not_limit(client):
    with db(client) as s:
        x = sym(s, ccy="CAD")
        bar(s, x, FRI, 50.0)
        store_minutes(s, x.id, [MinuteBar(utc("10:55", MON), 1, 1, 1, 55.0, 1)], "ibkr")
        s.commit()
        sid = x.id
    body = {"side": "BUY", "symbol_id": sid, "shares": 10}
    m = client.post("/api/accounts/1/orders/preview", json=body).json()
    assert Decimal(m["price_basis"]) == Decimal(55) and Decimal(m["est_cost"]) == Decimal(550)
    assert m["price_source"]["kind"] == "minute" and m["price_source"]["price"] == "55.0000"
    lim = client.post("/api/accounts/1/orders/preview",
                      json={**body, "order_type": "LIMIT", "limit_price": "52"}).json()
    assert Decimal(lim["price_basis"]) == Decimal(52) and lim["price_source"]["kind"] == "limit"


def test_a_slow_fetch_does_not_block_other_reads(s, engine):
    import threading

    from invstr.db import make_session_factory
    x, y = sym(s, "AAA"), sym(s, "BBB")
    bar(s, x, FRI, 100.0)
    bar(s, y, FRI, 50.0)
    s.commit()
    started, release = threading.Event(), threading.Event()

    def slow(sy, d):
        started.set()
        release.wait(5)
        return [MinuteBar(utc("9:50", MON), 1, 1, 1, 103.0, 1)]
    quotes.set_fetcher(slow)
    out = []

    def run():
        with make_session_factory(engine)() as s2:
            out.append(quotes.quote(s2, x.id, at(MON, 10, 0)))
    th = threading.Thread(target=run)
    th.start()
    assert started.wait(5)
    # the preview path and another symbol answer while AAA's fetch is in flight
    assert quotes.quote(s, x.id, at(MON, 10, 0), fetch=False)["price_kind"] == "close"
    release.set()
    th.join(5)
    assert out[0]["price"] == "103.0000"


def test_preview_never_fetches_but_uses_a_fresh_cache(client):
    with db(client) as s:
        x = sym(s, ccy="CAD")
        bar(s, x, FRI, 50.0)
        s.commit()
        sid = x.id
    calls = []
    quotes.set_fetcher(lambda sy, d: calls.append(1) or [MinuteBar(utc("10:55", MON), 1, 1, 1, 56.0, 1)])
    body = {"side": "BUY", "symbol_id": sid, "shares": 10}
    m = client.post("/api/accounts/1/orders/preview", json=body).json()
    assert calls == [] and m["price_source"]["kind"] == "close"
    assert client.get(f"/api/symbols/{sid}/quote").json()["price"] == "56.0000"
    m = client.post("/api/accounts/1/orders/preview", json=body).json()
    assert len(calls) == 1 and m["price_source"]["kind"] == "minute"
    assert Decimal(m["est_cost"]) == Decimal(560)


def test_prev_close_after_the_close_and_on_a_holiday(s):
    x = sym(s)
    bar(s, x, THU, 90.0)
    bar(s, x, FRI, 99.0)
    q = quotes.quote(s, x.id, at(MON, 17, 0))
    assert q["price_kind"] == "close" and q["prev_close"] == "90.0000" and q["change_pct"] == 10.0
    bar(s, x, date(2026, 11, 25), 110.0)
    q = quotes.quote(s, x.id, at(date(2026, 11, 26), 11, 0))  # US Thanksgiving
    assert q["market_open"] is False and q["price"] == "110.0000" and q["prev_close"] == "99.0000"


def _ext(info):
    def fetch(sy):
        if isinstance(info, Exception):
            raise info
        return info
    quotes.set_extended_fetcher(fetch)


def _epoch(dt):
    return int(dt.timestamp())


def test_extended_post(s):
    x = sym(s)
    bar(s, x, FRI, 149.30)
    _ext({"marketState": "POST", "postMarketPrice": 150.12,
          "postMarketTime": _epoch(at(FRI, 17, 0))})
    q = quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)
    assert q["extended"]["kind"] == "POST" and q["extended"]["price"] == "150.1200"
    assert q["extended"]["change"] == "0.82"
    assert q["extended"]["change_pct"] == 0.55
    assert q["extended"]["at"].startswith("2026-11-20T22:00:00")
    assert q["market_state"] == "POST" and q["close_at"] == "2026-11-20"


def test_extended_pre(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "PREPRE", "preMarketPrice": 98.0,
          "preMarketTime": _epoch(at(MON, 7, 0))})
    q = quotes.quote(s, x.id, at(MON, 7, 5), extended=True)
    assert q["extended"]["kind"] == "PRE" and q["extended"]["change_pct"] == -2.0
    assert q["market_state"] == "PRE" and q["close_at"] == "2026-11-20"


def test_extended_none_when_closed(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "CLOSED", "postMarketPrice": 101.0, "postMarketTime": 1})
    q = quotes.quote(s, x.id, at(MON, 2, 0), extended=True)
    assert q["extended"] is None and q["market_state"] == "CLOSED"


def test_extended_none_for_cad(s):
    x = sym(s, "RY", "CAD")
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "POST", "postMarketPrice": 101.0, "postMarketTime": 1})
    q = quotes.quote(s, x.id, at(FRI, 17, 0), extended=True)
    assert q["extended"] is None and q["market_state"] == "CLOSED"


def test_extended_missing_fields(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "POST"})
    q = quotes.quote(s, x.id, at(FRI, 17, 0), extended=True)
    assert q["extended"] is None and q["market_state"] == "POST"


def test_extended_fetch_failure_falls_back(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext(RuntimeError("down"))
    q = quotes.quote(s, x.id, at(FRI, 17, 0), extended=True)
    assert q["extended"] is None and q["market_state"] == "CLOSED"
    q = quotes.quote(s, x.id, at(MON, 10, 0), extended=True)
    assert q["market_state"] == "REGULAR"


def test_extended_cached_and_batch_skips_it(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    calls = []

    def fetch(sy):
        calls.append(1)
        return {"marketState": "POST", "postMarketPrice": 101.0,
                "postMarketTime": _epoch(at(FRI, 17, 0))}
    quotes.set_extended_fetcher(fetch)
    quotes.quote(s, x.id, at(FRI, 17, 0), extended=True)
    quotes.quote(s, x.id, at(FRI, 17, 0), extended=True)
    assert len(calls) == 1
    assert quotes.quote(s, x.id, at(FRI, 17, 0), fetch=False, extended=True)["extended"]["kind"] == "POST"
    b = quotes.quotes_for(s, [x.id], at(FRI, 17, 0))[x.id]
    assert b["extended"] is None and len(calls) == 1


def test_extended_is_opt_in_and_skipped_in_regular_hours(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    calls = []
    quotes.set_extended_fetcher(lambda sy: calls.append(1) or {"marketState": "POST"})
    q = quotes.quote(s, x.id, at(FRI, 17, 0))
    assert q["extended"] is None and q["market_state"] == "CLOSED"
    quotes.set_fetcher(lambda sy, d: [])
    q = quotes.quote(s, x.id, at(MON, 10, 0), extended=True)
    assert q["market_state"] == "REGULAR" and q["extended"] is None
    assert calls == []


def test_extended_base_from_yahoo_when_the_stored_close_is_older(s):
    x = sym(s)
    bar(s, x, THU, 90.0)
    _ext({"marketState": "POST", "regularMarketPrice": 100.0,
          "regularMarketTime": _epoch(at(FRI, 16, 0)),
          "postMarketPrice": 101.0, "postMarketTime": _epoch(at(FRI, 17, 0))})
    q = quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)
    assert q["extended"]["change"] == "1.00" and q["extended"]["change_pct"] == 1.0
    assert q["close_at"] == "2026-11-20"


def test_extended_no_trusted_base_is_none(s):
    x = sym(s)
    bar(s, x, THU, 90.0)
    _ext({"marketState": "POST", "postMarketPrice": 101.0, "postMarketTime": _epoch(at(FRI, 17, 0))})
    q = quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)
    assert q["extended"] is None and q["market_state"] == "POST"


def test_extended_stale_timestamp_ignored(s):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "POST", "postMarketPrice": 101.0, "postMarketTime": _epoch(at(FRI, 15, 0))})
    assert quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)["extended"] is None
    _ext({"marketState": "POST", "postMarketPrice": 101.0, "postMarketTime": _epoch(at(FRI, 17, 0))})
    assert quotes.quote(s, x.id, at(MON, 8, 0), extended=True)["extended"] is None  # over 24 h old


@pytest.mark.parametrize("bad", [float("nan"), "abc", None, -1, 0])
def test_extended_invalid_price_is_none(s, bad):
    x = sym(s)
    bar(s, x, FRI, 100.0)
    _ext({"marketState": "POST", "postMarketPrice": bad, "postMarketTime": _epoch(at(FRI, 17, 0))})
    q = quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)
    assert q["extended"] is None and q["market_state"] == "POST"


def test_extended_timeout_falls_back(s, monkeypatch):
    from invstr.services import outside
    x = sym(s)
    bar(s, x, FRI, 100.0)
    monkeypatch.setattr(quotes, "EXTENDED_DEADLINE", 0.05)
    import time
    def slow(sym_):
        time.sleep(0.5)
        return {}
    monkeypatch.setattr("yfinance.Ticker", lambda t: type("T", (), {"info": property(lambda self: slow(None))})())
    quotes.set_extended_fetcher(None)
    q = quotes.quote(s, x.id, at(FRI, 17, 5), extended=True)
    assert q["extended"] is None and q["market_state"] == "CLOSED"
    assert outside.FETCH_DEADLINE > 0.05
