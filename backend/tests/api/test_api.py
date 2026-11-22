from datetime import date, datetime, time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invstr.api.app import create_app
from invstr.calendar import TORONTO
from invstr.config import Config
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.engine import daily_run
from invstr.models import CashEntry, FxRate, Position, Run, Signal, Strategy, Symbol, Trade
from tests.engine.test_daily_run import D_LAST, FALL, START, _fx
from tests.fakes import FakeSource, make_bars
from tests.paper.helpers import FRI, MON, bar, hold, load_bars

SAT = datetime(2026, 11, 21, 12, 0, tzinfo=TORONTO)


def make_client(tmp_path, *, now=SAT, sources=None, search=None, ping=lambda: True, **cfg):
    config = Config(db_path=str(tmp_path / "api.db"), data_sources=["ibkr"], **cfg)
    app = create_app(config, sources=sources or [], start_jobs=False, clock=lambda: now,
                     symbol_search=search, gateway_ping=ping)
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def db(client):
    return client.app.state.session_factory()


def new_signal(client, ticker="AAA", side="BUY", rank=1.0, close="50.0000") -> int:
    with db(client) as s:
        sym = Symbol(ticker=ticker, currency="CAD", exchange="", name=ticker)
        s.add(sym)
        s.flush()
        st = s.scalar(select(Strategy))
        pos_id = None
        if side == "SELL":
            pos_id = hold(s, sym, 10, "40", strategy_id=st.id).id
        sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side=side,
                     close=Decimal(close), indicator_value=25.0, rank_score=rank,
                     status="NEW", position_id=pos_id)
        s.add(sig)
        s.commit()
        return sig.id


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_dashboard_fresh_db(client):
    d = client.get("/api/dashboard").json()
    assert d["account"]["total_cad"] == "100000.00"
    assert d["account"]["cad_cash"] == "100000.00" and d["account"]["usd_cash"] == "0.00"
    assert d["account"]["change_pct"] == "0.00" and d["account"]["open_count"] == 0
    assert d["last_run"] is None
    # The starting deposit is dated Friday's session (M8), which the first catch-up runs.
    assert d["problems"] == ["missed: 2026-11-20 not processed yet"]
    assert d["buy_signals"] == d["sell_signals"] == d["positions"] == []
    assert d["pending_orders"] == [] and d["auto_closed"] == []
    assert d["gateway"] is None  # not checked yet; the dashboard never pings
    client.app.state.monitor.check()
    assert client.get("/api/dashboard").json()["gateway"]["connected"] is True


def test_dashboard_gateway_down(tmp_path):
    with make_client(tmp_path, ping=lambda: False) as c:
        c.app.state.monitor.check()
        assert c.get("/api/dashboard").json()["gateway"]["connected"] is False


def test_act_creates_pending_order_filled_on_monday(client):
    sid = new_signal(client)
    r = client.post(f"/api/signals/{sid}/act", json={"risk_pct": "0.5"})
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["status"] == "PENDING" and o["fill_on"] == MON.isoformat()
    assert o["signal_id"] == sid and o["risk_pct"] == "0.5"
    d = client.get("/api/dashboard").json()
    assert [x["id"] for x in d["pending_orders"]] == [o["id"]] and d["buy_signals"] == []


def test_act_without_body_and_twice_conflicts(client):
    sid = new_signal(client)
    assert client.post(f"/api/signals/{sid}/act").status_code == 200
    assert client.post(f"/api/signals/{sid}/act").status_code == 409
    assert client.post("/api/signals/999/act").status_code == 404


def test_act_on_sell_signal(client):
    sid = new_signal(client, side="SELL")
    o = client.post(f"/api/signals/{sid}/act").json()
    assert o["side"] == "SELL" and o["position_id"] is not None


def test_skip(client):
    sid = new_signal(client)
    r = client.post(f"/api/signals/{sid}/skip")
    assert r.status_code == 200 and r.json()["status"] == "SKIPPED"
    assert client.post(f"/api/signals/{sid}/skip").status_code == 409
    assert client.get("/api/dashboard").json()["buy_signals"] == []


def test_sell_signal_has_shares_and_pnl(client):
    new_signal(client, side="SELL")
    with db(client) as s:
        sym = s.scalar(select(Symbol))
        load_bars(s, sym, [bar(FRI, 50.0)])
        s.commit()
    row = client.get("/api/dashboard").json()["sell_signals"][0]
    assert row["shares"] == 10 and row["unrealized_pnl"] == "100.00"
    assert row["ticker"] == "AAA" and row["strategy_name"] == "RSI 30/70"


def test_manual_order_and_cancel(client):
    new_signal(client)
    with db(client) as s:
        sym_id = s.scalar(select(Symbol.id))
    r = client.post("/api/orders", json={"symbol_id": sym_id, "side": "BUY"})
    assert r.status_code == 200 and r.json()["strategy_id"] is None
    assert client.post("/api/orders", json={"symbol_id": sym_id, "side": "BUY"}).status_code == 409
    assert client.post("/api/orders", json={"symbol_id": 999, "side": "BUY"}).status_code == 422
    oid = r.json()["id"]
    assert client.delete(f"/api/orders/{oid}").status_code == 204
    assert client.delete(f"/api/orders/{oid}").status_code == 409
    assert client.delete("/api/orders/999").status_code == 404


def test_cancel_restores_signal(client):
    sid = new_signal(client)
    oid = client.post(f"/api/signals/{sid}/act").json()["id"]
    client.delete(f"/api/orders/{oid}")
    assert [x["id"] for x in client.get("/api/dashboard").json()["buy_signals"]] == [sid]


def test_deposit_then_account(client):
    r = client.post("/api/account/deposit", json={"amount_cad": "250.005"})
    assert r.status_code == 200 and r.json()["CAD"] == "100250.01"
    a = client.get("/api/account").json()
    assert a["cad_cash"] == "100250.01" and a["total_cad"] == "100250.01"
    assert a["fx_charges_total"] == "0.00" and a["positions"] == {"CAD": [], "USD": []}


@pytest.mark.parametrize("amt", ["0", "-5", "NaN", "Infinity", "0.001", "abc"])
def test_deposit_rejects_bad_amounts(client, amt):
    assert client.post("/api/account/deposit", json={"amount_cad": amt}).status_code == 422


def test_convert_needs_rate_then_works_and_overdraw_400(tmp_path):
    with make_client(tmp_path) as c:
        body = {"from_ccy": "CAD", "to_ccy": "USD", "amount": "1000", "amount_is": "from"}
        assert c.post("/api/account/convert", json=body).status_code == 400  # no rate yet
        with db(c) as s:
            s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="t"))
            s.commit()
        r = c.post("/api/account/convert", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["CAD"] == "98985.00" and r.json()["USD"] == "714.29"
        big = {**body, "amount": "999999"}
        assert c.post("/api/account/convert", json=big).status_code == 400
        same = {**body, "to_ccy": "CAD"}
        assert c.post("/api/account/convert", json=same).status_code == 422
        assert c.get("/api/account").json()["fx_charges_total"] == "15.00"
        led = c.get("/api/account/ledger?limit=3").json()
        assert len(led) == 3 and led[0]["type"] == "cash"


def test_ledger_and_history(client):
    sid = new_signal(client, side="SELL")
    client.post(f"/api/signals/{sid}/act")
    led = client.get("/api/account/ledger").json()
    assert {r["type"] for r in led} == {"cash"}  # no fills until the next run
    assert client.get("/api/account/history").json() == []


def test_auto_closed_lists_recent_stops(client):
    new_signal(client, side="SELL")
    with db(client) as s:
        pos_id = s.scalar(select(Position.id))
        for d, reason in [(date(2026, 11, 19), "STOP"), (date(2026, 11, 1), "STOP"),
                          (date(2026, 11, 19), "SIGNAL")]:
            s.add(Trade(position_id=pos_id, side="SELL", shares=1, price=Decimal(1),
                        currency="CAD", fill_date=d, reason=reason))
        s.commit()
    got = client.get("/api/dashboard").json()["auto_closed"]
    assert len(got) == 1 and got[0]["reason"] == "STOP" and got[0]["ticker"] == "AAA"


def test_csv_import_with_bad_row(client):
    wid = client.get("/api/watchlists").json()[0]["id"]
    csv_text = "ticker,currency\nbad,EUR\nshop,cad\nAAPL,USD,\n"
    r = client.post(f"/api/watchlists/{wid}/import", content=csv_text,
                    headers={"content-type": "text/csv"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 2 and body["skipped"][0]["row"] == 2
    assert len(body["skipped"]) == 1
    items = client.get("/api/watchlists").json()[0]["items"]
    assert [(i["ticker"], i["currency"]) for i in items] == [("AAPL", "USD"), ("SHOP", "CAD")]
    again = client.post(f"/api/watchlists/{wid}/import", content="ticker,currency\nAAPL,USD\n")
    assert again.json()["added"] == 0 and again.json()["skipped"][0]["row"] == 2
    assert client.post(f"/api/watchlists/{wid}/import", content="a,b\n1,2\n").status_code == 422


def test_watchlist_crud(client):
    r = client.post("/api/watchlists", json={"name": "Tech"})
    assert r.status_code == 201
    wid = r.json()["id"]
    assert client.post("/api/watchlists", json={"name": "Tech"}).status_code == 409
    r = client.post(f"/api/watchlists/{wid}/items",
                    json={"ticker": " msft ", "currency": "USD", "exchange": "NASDAQ",
                          "con_id": 272093})
    assert r.status_code == 201 and r.json()["items"][0]["ticker"] == "MSFT"
    sym_id = r.json()["items"][0]["id"]
    client.post(f"/api/watchlists/{wid}/items", json={"ticker": "MSFT", "currency": "USD"})
    assert len(client.get("/api/watchlists").json()[1]["items"]) == 1
    assert client.delete(f"/api/watchlists/{wid}/items/{sym_id}").json()["items"] == []
    assert client.delete(f"/api/watchlists/{wid}/items/{sym_id}").status_code == 404
    assert client.delete(f"/api/watchlists/{wid}").status_code == 204
    assert client.delete(f"/api/watchlists/{wid}").status_code == 404
    bad = client.post(f"/api/watchlists/{wid}/items", json={"ticker": "X", "currency": "EUR"})
    assert bad.status_code in (404, 422)


def test_settings_get_put(client):
    s = client.get("/api/settings").json()
    assert s["risk_pct"] == "1.0" and s["relogin_weekday"] == 6
    r = client.put("/api/settings", json={"risk_pct": "2", "relogin_weekday": 3})
    assert r.status_code == 200 and r.json()["risk_pct"] == "2"
    assert client.app.state.monitor.relogin_weekday == 3
    assert client.get("/api/settings").json()["risk_pct"] == "2"


@pytest.mark.parametrize("body", [{"risk_pct": 0}, {"risk_pct": "NaN"}, {"concentration_pct": 101},
                                  {"relogin_weekday": 9}, {"bogus": 1}])
def test_settings_invalid_is_422(client, body):
    assert client.put("/api/settings", json=body).status_code == 422


def test_search_gateway_down_is_503(tmp_path):
    def down(q):
        raise SourceUnavailable("nope")

    with make_client(tmp_path, search=down) as c:
        r = c.get("/api/symbols/search?q=aapl")
        assert r.status_code == 503 and r.json() == {"detail": "IBKR gateway not connected"}


def test_search_ok(tmp_path):
    with make_client(tmp_path, search=lambda q: [SymbolRef("AAPL", "USD", "NASDAQ", 1)]) as c:
        assert c.get("/api/symbols/search?q=aapl").json() == [
            {"ticker": "AAPL", "currency": "USD", "exchange": "NASDAQ", "con_id": 1}]
        assert c.get("/api/symbols/search").status_code == 422


def test_runs_409_when_locked(client):
    assert daily_run.RUN_LOCK.acquire()
    try:
        assert client.post("/api/runs").status_code == 409
    finally:
        daily_run.RUN_LOCK.release()


def test_runs_list_and_problems_use_latest_attempt_per_day(client):
    with db(client) as s:
        t = datetime(2026, 11, 20, 22, 0)
        s.add(Run(market_date=FRI, started_at=t, status="FAILED", message="boom"))
        s.commit()
    d = client.get("/api/dashboard").json()
    assert d["last_run"]["status"] == "FAILED" and d["last_run"]["started_at"].endswith("Z")
    assert len(d["problems"]) == 1 and "boom" in d["problems"][0]
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=t, status="OK"))
        s.commit()
    d = client.get("/api/dashboard").json()
    assert d["last_run"]["status"] == "OK" and d["problems"] == []
    runs = client.get("/api/runs?limit=1").json()
    assert len(runs) == 1 and runs[0]["status"] == "OK"


def test_runs_partial_reported_as_problem(client):
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="PARTIAL",
                  message="stale FX rate from 2026-11-18"))
        s.commit()
    p = client.get("/api/dashboard").json()["problems"]
    assert len(p) == 1 and "stale FX" in p[0]


def test_full_flow_run_then_buy_signal(tmp_path):
    now = datetime.combine(D_LAST, time(18), tzinfo=TORONTO)
    src = FakeSource("fake", bars={"AAA": make_bars(START, FALL)}, fx=_fx())
    with make_client(tmp_path, now=now, sources=[src]) as c:
        wid = c.get("/api/watchlists").json()[0]["id"]
        c.post(f"/api/watchlists/{wid}/items", json={"ticker": "AAA", "currency": "CAD"})
        assert c.post("/api/runs").status_code == 202
        c.app.state.run_thread.join(timeout=60)
        d = c.get("/api/dashboard").json()
        assert d["last_run"]["status"] == "OK" and d["last_run"]["market_date"] == D_LAST.isoformat()
        assert d["last_run"]["sources"] and d["problems"] == []
        assert len(d["buy_signals"]) == 1
        sig = d["buy_signals"][0]
        assert sig["ticker"] == "AAA" and sig["fundable"] is True and sig["side"] == "BUY"
        assert sig["sizing"]["shares"] > 0 and sig["late"] is False
        assert d["account"]["change_pct"] == "0.00"
        assert len(c.get("/api/account/history").json()) == 1


def test_start_jobs_false_starts_no_scheduler(tmp_path):
    import threading
    with make_client(tmp_path) as c:
        names = [t.name for t in threading.enumerate()]
        assert not any("scheduler" in n.lower() or n.startswith("manual") for n in names)
        assert c.app.state.run_thread is None


def test_spa_fallback_and_api_404_json(tmp_path):
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>spa</html>")
    (static / "assets" / "a.js").write_text("console.log(1)")
    with make_client(tmp_path, static_dir=str(static)) as c:
        assert "spa" in c.get("/").text
        assert "spa" in c.get("/positions/3").text
        assert c.get("/assets/a.js").text == "console.log(1)"
        assert "spa" in c.get("/../../etc/passwd").text
        r = c.get("/api/nope")
        assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
        assert c.get("/api/health").json() == {"ok": True}


def test_no_static_dir_means_plain_404(client):
    assert client.get("/").status_code == 404


def test_money_is_never_a_float(client):
    new_signal(client)
    d = client.get("/api/dashboard").json()
    assert isinstance(d["account"]["total_cad"], str)
    assert isinstance(d["buy_signals"][0]["close"], str)
    assert isinstance(d["buy_signals"][0]["sizing"]["stop_price"], str)



def test_problems_report_missed_days_after_app_start(client):
    with db(client) as s:
        c = s.scalar(select(CashEntry))
        c.date = date(2026, 11, 16)  # app started Monday; Mon-Fri never processed
        s.commit()
    p = client.get("/api/dashboard").json()["problems"]
    assert p == [f"missed: 2026-11-{d} not processed yet" for d in (16, 17, 18, 19, 20)]
    with db(client) as s:
        s.add(Run(market_date=date(2026, 11, 16), started_at=datetime(2026, 11, 17), status="OK"))
        s.commit()
    assert "missed: 2026-11-16 not processed yet" not in client.get(
        "/api/dashboard").json()["problems"]


def test_problems_report_late_catch_up(client):
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 21), status="OK", late=True))
        s.commit()
    assert client.get("/api/dashboard").json()["problems"] == ["caught up late: 2026-11-20"]


def test_ibkr_client_ids_are_distinct(tmp_path, monkeypatch):
    from invstr.api import app as app_mod

    seen = []

    class Spy:
        name = "ibkr"

        def __init__(self, host, port, client_id):
            self.client_id = client_id
            seen.append(client_id)

        def ping(self):
            return True

        def search_symbols(self, q):
            return []

    monkeypatch.setattr(app_mod, "IbkrSource", Spy)
    config = Config(db_path=str(tmp_path / "ids.db"), data_sources=["ibkr"], ib_client_id=17)
    app = create_app(config, start_jobs=False, clock=lambda: SAT)
    assert sorted(seen) == [17, 18, 19] and len(set(seen)) == 3
    # run source gets the configured id
    assert app.state.sources[0].client_id == 17


@pytest.mark.parametrize("path,body", [
    ("/api/account/deposit", {"amount_cad": "1e40"}),
    ("/api/account/convert", {"from_ccy": "CAD", "to_ccy": "USD", "amount": "1e40"}),
])
def test_huge_amounts_are_422(client, path, body):
    assert client.post(path, json=body).status_code == 422


def test_csv_import_rejects_bad_bytes_and_long_tickers(client):
    wid = client.get("/api/watchlists").json()[0]["id"]
    url = f"/api/watchlists/{wid}/import"
    assert client.post(url, content=b"ticker,currency\n\xff\xfe,USD\n").status_code == 422
    r = client.post(url, content=f"ticker,currency\n{'A' * 21},USD\nOK,USD\n")
    assert r.json()["added"] == 1 and r.json()["skipped"][0]["row"] == 2
    assert "longer" in r.json()["skipped"][0]["reason"]


def test_upsert_symbol_creates_without_watchlist_items(client):
    from invstr.models import WatchlistItem
    body = {"ticker": "shop", "currency": "CAD", "exchange": "TSE", "con_id": 5}
    before = len(client.app.state.session_factory().scalars(select(WatchlistItem)).all())
    r = client.post("/api/symbols", json=body)
    assert r.status_code == 201 and r.json()["ticker"] == "SHOP"
    again = client.post("/api/symbols", json=body)
    assert again.status_code == 200 and again.json()["id"] == r.json()["id"]
    after = len(client.app.state.session_factory().scalars(select(WatchlistItem)).all())
    assert after == before


def test_sell_signal_hidden_once_position_closed(client):  # F3
    sid = new_signal(client, side="SELL")
    assert [r["id"] for r in client.get("/api/dashboard").json()["sell_signals"]] == [sid]
    with db(client) as s:
        # Closed without going through close_position (e.g. legacy data): safety net.
        pos = s.get(Position, s.get(Signal, sid).position_id)
        pos.status = "CLOSED"
        pos.closed_on = FRI
        s.commit()
    assert client.get("/api/dashboard").json()["sell_signals"] == []


def test_stop_out_removes_sell_signal_from_dashboard(client):  # F3
    from invstr.app_settings import AppSettings
    from invstr.paper.stops import process_stops

    sid = new_signal(client, side="SELL")  # 10 shares @ 40, stop 36
    with db(client) as s:
        sym_id = s.get(Signal, sid).symbol_id
        load_bars(s, s.get(Symbol, sym_id), [bar(FRI, 40.0), bar(MON, 37.0, low=35.0)])
        process_stops(s, MON, AppSettings())
        s.commit()
        assert s.get(Signal, sid).status == "SUPERSEDED"
    assert client.get("/api/dashboard").json()["sell_signals"] == []


def test_signal_rows_carry_run_days_ago(client):  # F4
    new_signal(client)  # run_date FRI
    assert client.get("/api/dashboard").json()["buy_signals"][0]["run_days_ago"] is None
    with db(client) as s:
        s.add(Run(market_date=date(2026, 11, 24), started_at=datetime(2026, 11, 24, 22),
                  status="OK"))
        s.commit()
    assert client.get("/api/dashboard").json()["buy_signals"][0]["run_days_ago"] == 2


def test_stale_fx_judged_against_latest_session(client):  # M6: SAT noon, session FRI
    with db(client) as s:
        s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="fake"))
        s.commit()
    assert client.get("/api/account").json()["stale_fx"] is False
    assert client.get("/api/dashboard").json()["account"]["stale_fx"] is False


def test_fx_older_than_latest_session_is_stale(client):  # M6
    with db(client) as s:
        s.add(FxRate(date=date(2026, 11, 19), usd_cad=Decimal("1.40"), source="fake"))
        s.commit()
    assert client.get("/api/account").json()["stale_fx"] is True
    assert client.get("/api/dashboard").json()["account"]["stale_fx"] is True


def test_signal_rows_carry_unfundable_reason(client):  # M7
    new_signal(client, close="50.0000")
    new_signal(client, ticker="PRICY", close="20000.0000")  # one share > 10% cap
    rows = {r["ticker"]: r for r in client.get("/api/dashboard").json()["buy_signals"]}
    assert rows["AAA"]["fundable"] is True and rows["AAA"]["unfundable_reason"] is None
    assert rows["PRICY"]["unfundable_reason"] == "no room under risk limits"


def test_first_run_snapshot_includes_starting_cash(tmp_path):  # M8
    # App first started on Saturday; the first catch-up runs Friday's session.
    src = FakeSource("fake", bars={"AAA": make_bars(START, FALL)}, fx=_fx())
    with make_client(tmp_path, sources=[src]) as c:
        assert c.get("/api/account/ledger").json()[0]["date"] == FRI.isoformat()
        with db(c) as s:
            daily_run.run_day(s, FRI, [src], late=False)
        [snap] = c.get("/api/account/history").json()
        assert snap["total_cad"] == "100000.00"


def test_yahoo_only_mode_never_touches_ibkr(tmp_path, monkeypatch):
    """Local development without IB Gateway: no gateway checks, search goes to Yahoo."""
    import invstr.api.app as app_mod
    from invstr.config import Config
    from invstr.data.types import SymbolRef

    def no_ibkr(*a, **k):
        raise AssertionError("IBKR must not be used in Yahoo-only mode")

    monkeypatch.setattr(app_mod, "IbkrSource", no_ibkr)
    monkeypatch.setattr(app_mod, "yahoo_search_symbols",
                        lambda q: [SymbolRef("SHOP", "CAD", "TSE")])
    config = Config(db_path=str(tmp_path / "y.db"), data_sources=["yahoo"])
    app = app_mod.create_app(config, start_jobs=False)
    with TestClient(app) as c:
        d = c.get("/api/dashboard").json()
        assert d["gateway"] is None and d["ibkr_enabled"] is False
        assert c.get("/api/symbols/search", params={"q": "shop"}).json()[0]["ticker"] == "SHOP"
        r = c.put("/api/settings", json={"relogin_weekday": 2})
        assert r.status_code == 200
