from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.models import (
    Account,
    CashEntry,
    DayReplay,
    DayScan,
    OutsideCache,
    Position,
    Run,
    Signal,
    Strategy,
    Symbol,
    Trade,
    WatchlistItem,
)
from invstr.paper.cash import balances
from invstr.services import outside
from tests.api.test_api import FRI, bar, client, db, hold, load_bars, new_account, new_signal  # noqa: F401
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
    assert {r["account_name"] for r in j["rows"]} == {"Paper account", "Other"}
    assert all(r["account_name"] != "Hidden" for r in j["rows"])
    assert j["rows"][0]["amount"] == "90.00" and j["rows"][0]["currency"] == "CAD"
    assert j["replays"] == []


def test_history_replay_summaries(client):  # noqa: F811
    sid = _sid(client)  # last close 50 on FRI
    with db(client) as s:
        sym = s.get(Symbol, sid)
        st = s.scalar(select(Strategy))
        hidden = Account(name="Hidden", kind="REPLAY")
        s.add(hidden)
        s.flush()
        s.add(DayReplay(strategy_id=st.id, account_id=hidden.id, days=1, start=FRI, end=FRI,
                        kind="INVESTING", months=6, status="DONE"))
        s.add(DayReplay(strategy_id=st.id, account_id=hidden.id, days=1, start=FRI, end=FRI,
                        kind="INVESTING", months=6, status="RUNNING"))
        closed = hold(s, sym, 10, "40", account_id=hidden.id)
        closed.status = "CLOSED"
        _trade(s, closed, "BUY", 10, "40", date(2026, 11, 13))
        _trade(s, closed, "SELL", 10, "44", date(2026, 11, 14))
        open_ = hold(s, sym, 10, "40", account_id=hidden.id)
        _trade(s, open_, "BUY", 10, "40", date(2026, 11, 13))
        s.commit()
    j = client.get(f"/api/stocks/{sid}/history").json()
    assert j["rows"] == []
    assert len(j["replays"]) == 1  # the running one is left out
    r = j["replays"][0]
    assert r["name"] == st.name and r["months"] == 6 and r["trades"] == 2
    # cost 800, proceeds 440 + 10 sh at the 50 close = 940 -> +17.5%
    assert r["return_pct"] == "17.5"
    assert set(r) == {"replay_id", "name", "months", "trades", "return_pct"}


def test_fundable_matches_dashboard_when_older_signal_takes_cash(client):  # noqa: F811
    strong = new_signal(client, "AAA", rank=9.0, close="50.0000")
    weak = new_signal(client, "BBB", rank=1.0, close="400.0000")
    with db(client) as s:
        ids = {k: s.get(Signal, v).symbol_id for k, v in (("strong", strong), ("weak", weak))}
        for sid in ids.values():
            load_bars(s, s.get(Symbol, sid), [bar(FRI, 50)])
        # leave cash for about one position: the stronger signal takes it first
        s.add(CashEntry(account_id=1, date=FRI, currency="CAD", kind="WITHDRAWAL",
                        amount=-(balances(s, as_of=FRI, account_id=1)["CAD"] - Decimal(520))))
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="OK"))
        s.commit()
    dash = client.get("/api/accounts/1/dashboard").json()["buy_signals"]
    want = {x["symbol_id"]: x["fundable"] for x in dash}
    assert want[ids["strong"]] is True and want[ids["weak"]] is False
    for key, sid in ids.items():
        got = client.get(f"/api/stocks/{sid}?account_id=1").json()
        mine = next(x for x in got["strategies"] if x["signal"])
        assert mine["signal"]["fundable"] == want[sid], key


def test_scan_markets_only_when_scan_on(client):  # noqa: F811
    sid = _sid(client)
    with db(client) as s:
        s.add(DayScan(date=date(2026, 11, 21), market="US", symbol_id=sid, rank=1, source="t",
                      gap_pct=1.0, rel_volume=1.0))
        s.commit()
    assert client.get(f"/api/stocks/{sid}?account_id=1").json()["scan_markets"] == []
    with db(client) as s:
        s.get(Account, 1).scan_on = True
        s.commit()
    assert client.get(f"/api/stocks/{sid}?account_id=1").json()["scan_markets"] == ["US"]


def test_resolve_slug(client):  # noqa: F811
    with db(client) as s:
        a = symbol(s, "NVDA", "USD")
        b = Symbol(ticker="CTC.A", currency="CAD", exchange="TSE", name="Canadian Tire")
        c = Symbol(ticker="BRK B", currency="USD", exchange="NYSE", name="Berkshire")
        s.add_all([b, c])
        s.commit()
        aid, bid, cid = a.id, b.id, c.id
    r = client.get("/api/stocks/resolve/NVDA")
    assert r.status_code == 200 and r.json()["id"] == aid and r.json()["slug"] == "NVDA"
    r = client.get("/api/stocks/resolve/CTC-A.TO")
    assert r.json()["id"] == bid and r.json()["currency"] == "CAD" and r.json()["slug"] == "CTC-A.TO"
    assert client.get("/api/stocks/resolve/BRK-B").json()["id"] == cid
    assert client.get("/api/stocks/resolve/NOPE").status_code == 404
    assert client.get("/api/stocks/resolve/NVDA.TO").status_code == 404
