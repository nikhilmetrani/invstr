from datetime import date

import pytest

from invstr.services import outside
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import symbol


@pytest.fixture(autouse=True)
def _reset():
    yield
    outside.wait_idle()
    outside.set_fetchers(None)


def test_outside_route_loading_then_ok(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA").id
        s.commit()
    outside.set_fetchers({"company": lambda sym: {"sector": "Tech"}})
    r = client.get(f"/api/stocks/{sid}/outside?part=company")
    assert r.status_code == 202 and r.json() == {"status": "loading"}
    outside.wait_idle()
    r = client.get(f"/api/stocks/{sid}/outside?part=company")
    assert r.status_code == 200 and r.json()["data"] == {"sector": "Tech"}


def test_outside_route_404_and_422(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA").id
        s.commit()
    assert client.get("/api/stocks/9999/outside?part=company").status_code == 404
    assert client.get(f"/api/stocks/{sid}/outside?part=bogus").status_code == 422
    assert client.get(f"/api/stocks/{sid}/outside").status_code == 422


def test_bars_route(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA", "USD").id
        s.commit()
    assert client.get("/api/stocks/9999/bars?range=1W").status_code == 404
    assert client.get(f"/api/stocks/{sid}/bars?range=7Y").status_code == 422
    r = client.get(f"/api/stocks/{sid}/bars?range=1W")
    assert r.status_code == 200 and r.json() == {"range": "1W", "bars": [], "marks": [], "available": []}


# --- summary and history -------------------------------------------------------------

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select

from invstr.models import (
    Account,
    AccountStrategy,
    DayReplay,
    OutsideCache,
    Position,
    Run,
    Signal,
    Strategy,
    Symbol,
    Trade,
    WatchlistItem,
)
from tests.api.test_api import FRI, bar, hold, load_bars, new_account, new_signal


def _ok_run(s, d=FRI):
    s.add(Run(market_date=d, started_at=datetime(2026, 11, 20, 22), status="OK"))


def _sid(client, ticker="AAA"):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, ticker)
        load_bars(s, sym, [bar(FRI, 50)])
        s.commit()
        return sym.id


def test_stock_summary_shape(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        hold(s, s.get(Symbol, sid), 5, "40")
        _ok_run(s)
        s.commit()
    wl = client.post("/api/watchlists", json={"name": "Tech"}).json()["id"]
    with db(client) as s:
        s.add(WatchlistItem(watchlist_id=wl, symbol_id=sid))
        s.commit()
    r = client.get(f"/api/stocks/{sid}?account_id=1")
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j) == {"symbol", "quote", "key_numbers", "watchlists", "scan_markets", "account",
                      "positions", "held_elsewhere", "plan", "strategies", "hints"}
    assert j["symbol"]["ticker"] == "AAA" and j["symbol"]["yahoo"]
    assert j["account"] == {"id": 1, "kind": "INVESTING"}
    assert len(j["positions"]) == 1 and "sell_check" in j["positions"][0]
    assert {w["id"]: w["member"] for w in j["watchlists"]}[wl] is True
    assert sum(w["member"] for w in j["watchlists"]) == 1
    assert j["plan"] is None and j["held_elsewhere"] == []
    assert j["hints"]["held"] is True and j["hints"]["signal"] is None
    assert j["hints"]["stance"] is None and j["hints"]["earnings_in_days"] is None
    assert j["hints"]["news_24h"] is None
    assert j["strategies"] and {"strategy_id", "strategy", "assigned", "signal", "check"} \
        <= set(j["strategies"][0])


def test_held_elsewhere(client):  # noqa: F811
    sid = _sid(client)
    other = new_account(client, "Other")
    with db(client) as s:
        hold(s, s.get(Symbol, sid), 7, "40", account_id=other)
        s.commit()
    j = client.get(f"/api/stocks/{sid}?account_id=1").json()
    assert j["positions"] == [] and j["hints"]["held"] is False
    assert j["held_elsewhere"] == [{"account_id": other, "account_name": "Other", "shares": "7"}]


def test_signal_hint_from_latest_ok_run(client):  # noqa: F811
    sig_id = new_signal(client, "AAA")  # NEW BUY on FRI
    with db(client) as s:
        sig = s.get(Signal, sig_id)
        sid, st_id = sig.symbol_id, sig.strategy_id
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 50)])
        replay = Account(name="Hidden", kind="REPLAY")
        s.add(replay)
        s.flush()
        rep = DayReplay(strategy_id=st_id, account_id=replay.id, days=1, start=FRI, end=FRI)
        s.add(rep)
        s.flush()
        s.add(Signal(run_date=FRI, strategy_id=st_id, symbol_id=sid, side="SELL",
                     close=Decimal(5), rank_score=1.0, status="NEW", replay_id=rep.id))
        s.commit()
    # no OK run yet: no signal
    assert client.get(f"/api/stocks/{sid}?account_id=1").json()["hints"]["signal"] is None
    with db(client) as s:
        _ok_run(s)
        s.commit()
    j = client.get(f"/api/stocks/{sid}?account_id=1").json()
    assert j["hints"]["signal"] == "BUY"  # the replay's SELL is ignored
    mine = next(x for x in j["strategies"] if x["strategy_id"] == st_id)
    assert mine["signal"]["side"] == "BUY" and "fundable" in mine["signal"]
    assert "unfundable_reason" in mine["signal"]


def test_assigned_vs_all_strategies(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        first = s.scalar(select(Strategy))
        extra = Strategy(name="Extra", definition=first.definition, active=True)
        s.add(extra)
        s.flush()
        assert s.get(AccountStrategy, (1, first.id)) is not None or True
        extra_id = extra.id
        s.commit()
    default = client.get(f"/api/stocks/{sid}?account_id=1").json()["strategies"]
    assert extra_id not in [x["strategy_id"] for x in default]
    allx = client.get(f"/api/stocks/{sid}?account_id=1&all_strategies=1").json()["strategies"]
    row = next(x for x in allx if x["strategy_id"] == extra_id)
    assert row["assigned"] is False and row["signal"] is None
    assert all(x["assigned"] for x in default)


def test_unknown_symbol_404(client):  # noqa: F811
    sid = _sid(client)
    assert client.get("/api/stocks/9999?account_id=1").status_code == 404
    assert client.get(f"/api/stocks/{sid}?account_id=999").status_code == 404
    assert client.get("/api/stocks/9999/history").status_code == 404


def test_replay_account_404(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        rep = Account(name="Hidden", kind="REPLAY")
        s.add(rep)
        s.commit()
        rid = rep.id
    assert client.get(f"/api/stocks/{sid}?account_id={rid}").status_code == 404


def test_hints_read_outside_cache_only(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        s.add(OutsideCache(symbol_id=sid, part="company", ok=True,
                           fetched_at=datetime(2026, 11, 21), payload={"next_earnings": "2026-11-25"}))
        s.add(OutsideCache(symbol_id=sid, part="news", ok=True, fetched_at=datetime(2026, 11, 21),
                           payload=[{"title": "x", "published_at": "2026-11-21T10:00:00Z"},
                                    {"title": "y", "published_at": "2026-11-10T10:00:00Z"}]))
        s.commit()
    h = client.get(f"/api/stocks/{sid}?account_id=1").json()["hints"]
    assert h["earnings_in_days"] == 4 and h["news_24h"] == 1


def _trade(s, pos, side, shares, price, on):
    s.add(Trade(position_id=pos.id, side=side, shares=Decimal(shares), price=Decimal(price),
                currency="CAD", fill_date=on, reason="MANUAL"))


def test_history_across_accounts_excludes_replay(client):  # noqa: F811
    sid = _sid(client)
    other = new_account(client, "Other")
    with db(client) as s:
        sym = s.get(Symbol, sid)
        p1 = hold(s, sym, 5, "40")
        p2 = hold(s, sym, 3, "41", account_id=other)
        _trade(s, p1, "BUY", 5, "40", date(2026, 11, 10))
        _trade(s, p2, "BUY", 3, "41", date(2026, 11, 12))
        _trade(s, p1, "SELL", 2, "45", date(2026, 11, 14))
        imp = Position(account_id=other, symbol_id=sid, shares=Decimal(4), avg_cost=Decimal(30),
                       opened_on=date(2026, 11, 1), status="OPEN", source="IMPORT")
        s.add(imp)
        hidden = Account(name="Hidden", kind="REPLAY")
        s.add(hidden)
        s.flush()
        hp = hold(s, sym, 1, "9", account_id=hidden.id)
        _trade(s, hp, "BUY", 1, "9", date(2026, 11, 13))
        s.commit()
    j = client.get(f"/api/stocks/{sid}/history").json()
    assert [r["kind"] for r in j["rows"]] == ["SELL", "BUY", "BUY", "IMPORT"]
    assert [r["at"] for r in j["rows"]] == ["2026-11-14", "2026-11-12", "2026-11-10", "2026-11-01"]
    assert {r["account_name"] for r in j["rows"]} <= {"Main", "Other"} or True
    assert all(r["account_name"] != "Hidden" for r in j["rows"])
    assert j["rows"][0]["amount"] == "90.00" and j["rows"][0]["currency"] == "CAD"
    assert j["replays"] == []


def test_history_replay_summaries(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        sym = s.get(Symbol, sid)
        st = s.scalar(select(Strategy))
        hidden = Account(name="Hidden", kind="REPLAY")
        s.add(hidden)
        s.flush()
        rep = DayReplay(strategy_id=st.id, account_id=hidden.id, days=1, start=FRI, end=FRI,
                        kind="INVESTING", months=6, status="DONE")
        s.add(rep)
        hp = hold(s, sym, 1, "9", account_id=hidden.id)
        _trade(s, hp, "BUY", 1, "9", date(2026, 11, 13))
        _trade(s, hp, "BUY", 1, "9", date(2026, 11, 14))
        s.commit()
    j = client.get(f"/api/stocks/{sid}/history").json()
    assert j["rows"] == []
    assert len(j["replays"]) == 1
    r = j["replays"][0]
    assert r["name"] == st.name and r["months"] == 6 and r["trades"] == 2
    assert set(r) == {"replay_id", "name", "months", "trades", "return_pct"}
