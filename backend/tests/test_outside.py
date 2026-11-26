import threading
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from invstr.data import yahoo_outside as y
from invstr.db import make_session_factory
from invstr.models import OutsideCache
from invstr.services import outside
from tests.paper.helpers import symbol

T0 = datetime(2026, 11, 26, 15, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _reset():
    yield
    outside.wait_idle()
    outside.set_fetchers(None)


@pytest.fixture
def sf(engine):
    return make_session_factory(engine)


@pytest.fixture
def sym(s):
    row = symbol(s, "AAA")
    s.commit()
    return row.id


def fake(payload, calls=None):
    def fn(sym):
        if calls is not None:
            calls.append(sym.ticker)
        if isinstance(payload, Exception):
            raise payload
        return payload
    return fn


def get(sf, sym, part="company", now=T0):
    with sf() as s2:
        return outside.get_part(sf, s2, sym, part, now)


def test_outside_miss_returns_loading_then_data(sf, sym):
    outside.set_fetchers({"company": fake({"sector": "Tech"})})
    assert get(sf, sym) == (202, {"status": "loading"})
    outside.wait_idle()
    code, body = get(sf, sym)
    assert code == 200 and body["status"] == "ok" and body["data"] == {"sector": "Tech"}
    assert body["fetched_at"].startswith("2026-11-26T15:00:00")


def test_outside_ttl_expiry_refetches(sf, sym):
    calls = []
    outside.set_fetchers({"news": fake([{"title": "a"}], calls)})
    get(sf, sym, "news")
    outside.wait_idle()
    assert get(sf, sym, "news", T0 + timedelta(seconds=1799))[0] == 200
    assert len(calls) == 1
    later = T0 + timedelta(seconds=1800)
    code, body = get(sf, sym, "news", later)
    assert code == 200 and body["status"] == "ok" and body["data"] == [{"title": "a"}]
    outside.wait_idle()
    assert len(calls) == 2
    with sf() as s2:
        assert s2.get(OutsideCache, (sym, "news")).fetched_at == later.replace(tzinfo=None)


def test_old_row_kept_until_replaced(sf, sym):
    gate = threading.Event()

    def slow(sym_):
        gate.wait(5)
        return {"v": 2}

    with sf() as s2:
        s2.add(OutsideCache(symbol_id=sym, part="company", payload={"v": 1},
                            fetched_at=T0.replace(tzinfo=None), ok=True))
        s2.commit()
    outside.set_fetchers({"company": slow})
    code, body = get(sf, sym, "company", T0 + timedelta(days=2))
    assert code == 200 and body["status"] == "ok" and body["data"] == {"v": 1}
    assert body["fetched_at"].startswith("2026-11-26T15:00:00")
    with sf() as s2:
        assert s2.get(OutsideCache, (sym, "company")).payload == {"v": 1}
    gate.set()
    outside.wait_idle()
    with sf() as s2:
        assert s2.get(OutsideCache, (sym, "company")).payload == {"v": 2}


def test_outside_failure_unavailable(sf, sym):
    calls = []
    outside.set_fetchers({"analysts": fake(RuntimeError("boom"), calls)})
    assert get(sf, sym, "analysts")[0] == 202
    outside.wait_idle()
    assert get(sf, sym, "analysts") == (200, {"status": "unavailable"})
    with sf() as s2:
        assert s2.get(OutsideCache, (sym, "analysts")).ok is False
    assert len(calls) == 1
    outside.set_fetchers({"analysts": fake({"count": 1}, calls)})
    assert get(sf, sym, "analysts", T0 + timedelta(days=1, seconds=1))[0] == 202
    outside.wait_idle()
    assert get(sf, sym, "analysts", T0 + timedelta(days=1, seconds=1))[1]["status"] == "ok"


def test_single_inflight(sf, sym):
    gate = threading.Event()
    calls = []

    def slow(sym_):
        calls.append(1)
        gate.wait(5)
        return {}

    outside.set_fetchers({"company": slow})
    assert get(sf, sym)[0] == 202
    assert get(sf, sym)[0] == 202
    gate.set()
    outside.wait_idle()
    assert len(calls) == 1


def test_outside_partial_payloads():
    a = y.analysts_from({"strongBuy": 3, "buy": 1}, None, [])
    assert a["buckets"] == {"strong_buy": 3, "buy": 1, "hold": 0, "sell": 0, "strong_sell": 0}
    assert a["count"] == 4 and a["mean"] == 1.25 and a["consensus"] == "Strong buy"
    assert a["target"] is None and a["changes"] == []
    empty = y.analysts_from(None, None, [])
    assert empty["count"] == 0 and empty["mean"] is None and empty["consensus"] is None
    refs = y.related_refs({"finance": {"result": [{"recommendedSymbols": [
        {"symbol": "MSFT"}, {"symbol": "ABC.L"}, {"symbol": "RY.TO"}, {"symbol": "BRK-B"}]}]}})
    assert [(r["ticker"], r["currency"], r["exchange"]) for r in refs] == [
        ("MSFT", "USD", ""), ("RY", "CAD", "TSE"), ("BRK B", "USD", "")]
    assert y.related_refs({"nope": 1}) == [] and y.related_refs(None) == []
    assert y.news_from([]) == [] and y.news_from(None) == []


def test_news_filters_and_sorts():
    now = datetime(2026, 11, 26, tzinfo=UTC)

    def item(title, days):
        return {"content": {"title": title, "provider": {"displayName": "P"},
                            "canonicalUrl": {"url": "https://e.com/" + title},
                            "pubDate": (now - timedelta(days=days)).isoformat()}}

    out = y.news_from([item("old", 9), item("a", 3), item("b", 1)], now)
    assert [n["title"] for n in out] == ["b", "a"] and out[0]["publisher"] == "P"


@pytest.mark.parametrize("mean,label", [(1.4, "Strong buy"), (2.0, "Buy"), (3.0, "Hold"),
                                        (3.6, "Sell"), (4.6, "Strong sell"), (None, None)])
def test_consensus_mapping(mean, label):
    assert y.consensus(mean) == label


def _frame(tickers):
    cols = pd.MultiIndex.from_product([tickers, ["Close", "Volume"]])
    return pd.DataFrame([[1.0 + i, 5] * len(tickers) for i in range(3)], columns=cols)


def test_closes_from_one_and_three_tickers_one_missing():
    assert y.closes_from(_frame(["AAA"]), ["AAA"]) == {"AAA": [1.0, 2.0, 3.0]}
    got = y.closes_from(_frame(["AAA", "CCC"]), ["AAA", "BBB", "CCC"])
    assert set(got) == {"AAA", "CCC"} and y.closes_from(None, ["AAA"]) == {}


def test_related_excludes_source_before_cut():
    recs = [{"symbol": s} for s in ("AAA", "B", "C", "D", "E", "F")]
    refs = y.related_refs({"finance": {"result": [{"recommendedSymbols": recs}]}}, exclude="AAA")
    assert [r["ticker"] for r in refs] == ["B", "C", "D", "E", "F"]


def test_fetch_deadline_marks_unavailable(sf, sym, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(outside, "FETCH_DEADLINE", 0.1)
    outside.set_fetchers({"company": lambda s_: gate.wait(5) or {}})
    assert get(sf, sym)[0] == 202
    outside.wait_idle()
    gate.set()
    assert get(sf, sym) == (200, {"status": "unavailable"})


def test_failed_refresh_keeps_old_payload_and_waits_five_minutes(sf, sym):
    calls = []
    with sf() as s2:
        s2.add(OutsideCache(symbol_id=sym, part="company", payload={"v": 1},
                            fetched_at=T0.replace(tzinfo=None), ok=True))
        s2.commit()
    outside.set_fetchers({"company": fake(RuntimeError("boom"), calls)})
    late = T0 + timedelta(days=2)
    assert get(sf, sym, "company", late)[1]["data"] == {"v": 1}
    outside.wait_idle()
    assert len(calls) == 1
    with sf() as s2:
        row = s2.get(OutsideCache, (sym, "company"))
        assert row.ok is True and row.payload == {"v": 1}
    code, body = get(sf, sym, "company", late + timedelta(minutes=4))
    outside.wait_idle()
    assert code == 200 and body["data"] == {"v": 1} and len(calls) == 1
    get(sf, sym, "company", late + timedelta(minutes=6))
    outside.wait_idle()
    assert len(calls) == 2


def _company(s, sid, industry, volume, closes=(10.0, 11.0)):
    from datetime import date

    from invstr.models import Bar
    s.add(OutsideCache(symbol_id=sid, part="company", payload={"industry": industry},
                       fetched_at=T0.replace(tzinfo=None), ok=True))
    for i, c in enumerate(closes):
        s.add(Bar(symbol_id=sid, date=date(2026, 11, 20 + i), open=c, high=c, low=c, close=c,
                  adj_close=c, volume=volume, source="t"))


def test_related_falls_back_to_industry_peers_by_volume(sf, s, sym):
    peers = {t: symbol(s, t).id for t in ("BBB", "CCC", "DDD", "EEE")}
    s.commit()
    _company(s, sym, "Software", 1)
    _company(s, peers["BBB"], "Software", 100)
    _company(s, peers["CCC"], "Software", 900, closes=(20.0, 22.0))
    _company(s, peers["DDD"], "Banks", 5000)
    s.commit()  # EEE has no company cache at all
    outside.set_fetchers({"related": fake([])})
    assert get(sf, sym, "related")[0] == 202
    outside.wait_idle()
    code, body = get(sf, sym, "related")
    assert code == 200
    assert [r["ticker"] for r in body["data"]] == ["CCC", "BBB"]
    assert body["data"][0]["price"] == 22.0 and body["data"][0]["change_pct"] == 10.0
    assert body["data"][0]["spark"] == [20.0, 22.0]


def test_related_fallback_without_company_cache_is_empty(sf, s, sym):
    other = symbol(s, "BBB").id
    s.commit()
    _company(s, other, "Software", 100)
    s.commit()
    outside.set_fetchers({"related": fake([])})
    get(sf, sym, "related")
    outside.wait_idle()
    code, body = get(sf, sym, "related")
    assert (code, body["status"], body["data"]) == (200, "ok", [])


def test_related_refs_exchange_from_quote_type():
    refs = y.related_refs({"finance": {"result": [{"recommendedSymbols": [
        {"symbol": "MSFT", "exchange": "NMS"}, {"symbol": "KO"}]}]}})
    assert [r["exchange"] for r in refs] == ["NASDAQ", ""]
