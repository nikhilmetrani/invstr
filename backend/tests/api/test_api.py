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
from invstr.models import (
    Account,
    AccountSnapshot,
    CashEntry,
    DayReplay,
    FxRate,
    PlanStep,
    Position,
    Run,
    Signal,
    Strategy,
    Symbol,
    Trade,
)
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




A = "/api/accounts/1"


def new_account(client, name="Second", cash="50000") -> int:
    r = client.post("/api/accounts", json={"name": name, "starting_cash_cad": cash})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def usd_symbol(client, ticker="UUU", close=50.0, rate="1.40") -> int:
    with db(client) as s:
        sym = Symbol(ticker=ticker, currency="USD", exchange="", name=ticker)
        s.add(sym)
        s.add(FxRate(date=FRI, usd_cad=Decimal(rate), source="t"))
        s.flush()
        load_bars(s, sym, [bar(FRI, close)])
        s.commit()
        return sym.id


def cad_symbol_id(client, signal_id: int) -> int:
    with db(client) as s:
        return s.get(Signal, signal_id).symbol_id


def priced(client, signal_id: int, close=50.0) -> int:
    with db(client) as s:
        sym = s.get(Symbol, s.get(Signal, signal_id).symbol_id)
        load_bars(s, sym, [bar(FRI, close)])
        s.commit()
        return sym.id


def test_accounts_list_has_today_change(client):
    rows = client.get("/api/accounts").json()
    assert rows[0]["today_change_cad"] == "0.00"  # no earlier snapshot


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_unknown_account_404(client):
    for method, path, body in [
        ("get", "/dashboard", None), ("get", "/settings", None), ("get", "/history", None),
        ("get", "/ledger", None),
        ("put", "/settings", {"platform": "x"}),
        ("post", "/deposit", {"amount_cad": "5"}),
        ("post", "/convert", {"from_ccy": "CAD", "to_ccy": "USD", "amount": "5"}),
        ("post", "/orders", {"side": "BUY", "symbol_id": 1, "shares": 1}),
        ("post", "/orders/preview", {"side": "BUY", "symbol_id": 1, "shares": 1}),
        ("delete", "/orders/1", None), ("post", "/signals/1/skip", None),
        ("put", "/positions/1/stop", {"stop_price": None}),
    ]:
        r = client.request(method, f"/api/accounts/99{path}", json=body)
        assert r.status_code == 404, (method, path, r.status_code)
        assert r.json() == {"detail": "account not found"}


def test_old_unscoped_routes_are_gone(client):
    for method, path in [("get", "/api/dashboard"), ("get", "/api/account"),
                         ("post", "/api/signals/1/act"), ("post", "/api/orders")]:
        assert client.request(method, path).status_code in (404, 405)


def test_create_account_and_list(client):
    r = client.post("/api/accounts", json={"name": " Wealthsimple ", "platform": "WS",
                                           "starting_cash_cad": "25000"})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["name"] == "Wealthsimple" and created["platform"] == "WS"
    assert created["total_cad"] == "25000.00"
    assert client.post("/api/accounts", json={"name": "Wealthsimple"}).status_code == 409
    assert client.post("/api/accounts", json={"name": "   "}).status_code == 422
    rows = client.get("/api/accounts").json()
    assert [(x["id"], x["name"], x["total_cad"]) for x in rows] == [
        (1, "Paper account", "100000.00"), (created["id"], "Wealthsimple", "25000.00")]
    assert set(rows[0]) == {"id", "name", "platform", "kind", "total_cad", "change_pct",
                            "today_change_cad"}
    # no starting cash given: an empty account
    bare = client.post("/api/accounts", json={"name": "Empty"}).json()
    assert bare["total_cad"] == "0.00"
    assert client.get(f"/api/accounts/{bare['id']}/dashboard").json()["account"]["total_cad"] == "0.00"


def test_summary_total_row(client):
    new_account(client, "Second", "50000")
    rows = client.get("/api/accounts/summary").json()
    assert [r["account_id"] for r in rows] == [1, 2, None]
    assert rows[-1]["name"] == "Total" and rows[-1]["total_cad"] == "150000.00"
    assert rows[0]["total_cad"] == "100000.00" and rows[1]["name"] == "Second"


def test_summary_rows_carry_setup(client):
    day = client.post("/api/accounts", json={"name": "D", "kind": "DAY", "starting_cash_cad": "25000"}).json()
    rows = client.get("/api/accounts/summary").json()
    first = next(r for r in rows if r["account_id"] == 1)["setup"]
    assert first["watchlists_all"] is True and first["auto_trade"] is False and first["day"] is None
    assert first["strategy_count"] == 1 and first["scan_on"] is False and first["watchlist_count"] == 0
    d = next(r for r in rows if r["account_id"] == day["id"])["setup"]
    assert d["day"] == {"max_open_positions": 5, "max_trades_per_day": 10}
    assert d["scan_on"] is True and d["scan_markets"] == ["US"] and d["scan_top_n"] == 10
    assert rows[-1]["account_id"] is None and rows[-1]["setup"] is None


def test_account_settings_get_put(client):
    s = client.get(f"{A}/settings").json()
    assert s["name"] == "Paper account" and s["risk_pct"] == "1.0"
    assert s["fx_fee_kind"] == "PCT" and s["fx_fee_value"] == "1.5"
    b = new_account(client)  # copies this account's settings, so create it before editing
    assert s["strategy_ids"] == [1] and set(s) == {
        "name", "platform", "risk_pct", "concentration_pct", "stop_pct",
        "commission_per_trade", "fx_fee_kind", "fx_fee_value", "strategy_ids", "auto_trade",
        "watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n",
        "short_enabled", "short_margin_pct", "borrow_fee_pct", "short_stop_pct", "max_short_pct"}
    assert s["short_enabled"] is False and s["max_short_pct"] == "30"
    r = client.put(f"{A}/settings", json={"short_enabled": True, "max_short_pct": None})
    assert r.status_code == 200 and r.json()["short_enabled"] is True
    assert r.json()["max_short_pct"] is None
    r = client.put(f"{A}/settings", json={"risk_pct": "2", "fx_fee_kind": "FIXED",
                                          "fx_fee_value": "9.99", "name": "Main",
                                          "strategy_ids": []})
    assert r.status_code == 200, r.text
    got = client.get(f"{A}/settings").json()
    assert got["risk_pct"] == "2" and got["fx_fee_kind"] == "FIXED" and got["name"] == "Main"
    assert got["strategy_ids"] == [] and got["auto_trade"] is False
    r = client.put(f"{A}/settings", json={"auto_trade": True})
    assert r.status_code == 200 and r.json()["auto_trade"] is True
    assert client.get(f"{A}/settings").json()["auto_trade"] is True
    # other accounts untouched
    assert client.get(f"/api/accounts/{b}/settings").json()["risk_pct"] == "1.0"


@pytest.mark.parametrize("body", [
    {"risk_pct": "0"}, {"risk_pct": "101"}, {"stop_pct": "100"}, {"fx_fee_kind": "BOGUS"},
    {"fx_fee_value": "-1"}, {"commission_per_trade": "-1"}, {"name": "  "}, {"risk_pct": "NaN"},
    {"strategy_ids": [999]}, {"bogus": 1},
])
def test_account_settings_invalid_is_422(client, body):
    assert client.put(f"{A}/settings", json=body).status_code == 422


def test_account_stock_setting_patch(client):
    wl = client.post("/api/watchlists", json={"name": "Tech"}).json()["id"]
    got = client.get(f"{A}/settings").json()
    assert (got["watchlists_all"], got["watchlist_ids"], got["scan_on"]) == (True, [], False)
    assert (got["scan_markets"], got["scan_top_n"]) == (["US", "CA"], 10)
    r = client.patch(A, json={"watchlists_all": False, "watchlist_ids": [wl], "scan_on": True,
                              "scan_markets": ["CA"], "scan_top_n": 25})
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("watchlists_all", "watchlist_ids", "scan_on",
                                     "scan_markets", "scan_top_n")} == {
        "watchlists_all": False, "watchlist_ids": [wl], "scan_on": True,
        "scan_markets": ["CA"], "scan_top_n": 25}
    assert client.get(f"{A}/settings").json()["scan_markets"] == ["CA"]
    # the settings PUT takes them too
    r = client.put(f"{A}/settings", json={"scan_on": False})
    assert r.status_code == 200 and r.json()["scan_on"] is False


@pytest.mark.parametrize("body", [
    {"watchlist_ids": [999]}, {"scan_on": True, "scan_markets": []},
    {"scan_markets": ["EU"]}, {"scan_top_n": 0}, {"scan_top_n": 51},
])
def test_account_stock_setting_invalid_is_422(client, body):
    assert client.patch(A, json=body).status_code == 422
    assert client.get(f"{A}/settings").json()["scan_top_n"] == 10


def test_new_accounts_get_stock_defaults_by_kind(client):
    inv = client.post("/api/accounts", json={"name": "Inv"}).json()["id"]
    day = client.post("/api/accounts", json={"name": "Day", "kind": "DAY"}).json()["id"]
    i = client.get(f"/api/accounts/{inv}/settings").json()
    d = client.get(f"/api/accounts/{day}/settings").json()
    assert (i["watchlists_all"], i["scan_on"], i["scan_markets"]) == (True, False, ["US", "CA"])
    assert (d["watchlists_all"], d["scan_on"], d["scan_markets"]) == (False, True, ["US"])


def test_account_settings_duplicate_name_is_422(client):
    new_account(client, "Other")
    assert client.put(f"{A}/settings", json={"name": "Other"}).status_code == 422


def test_strategies(client):
    rows = client.get("/api/strategies").json()
    from invstr.strategy.library import LIBRARY, SHORT_LIBRARY
    assert rows[0]["id"] == 1 and rows[0]["name"] == "RSI 30/70"
    assert [r["name"] for r in rows[1:]] == [n for n, _ in LIBRARY + SHORT_LIBRARY]


def test_dashboard_fresh_db(client):
    d = client.get(f"{A}/dashboard").json()
    a = d["account"]
    assert a["total_cad"] == "100000.00"
    assert a["cad_cash"] == "100000.00" and a["usd_cash"] == "0.00"
    assert a["buying_power"] == {"CAD": "100000.00", "USD": "0.00"}
    assert a["fx_fees_cad"] == "0.00" and a["change_pct"] == "0.00"
    assert a["today_change_cad"] == "0.00" and a["usd_cad"] is None
    assert a["auto_trade"] is False
    assert d["last_run"] is None
    # The starting deposit is dated Friday's session (M8), which the first catch-up runs.
    assert "problems" not in d
    assert [n["key"] for n in client.get("/api/status").json()["notifications"]] == [
        "missed:2026-11-20:2026-11-20"]
    assert d["buy_signals"] == d["sell_signals"] == d["positions"] == []
    assert d["pending_orders"] == [] and d["recent_closed"] == []
    assert d["gateway"] is None  # not checked yet; the dashboard never pings
    client.app.state.monitor.check()
    assert client.get(f"{A}/dashboard").json()["gateway"]["connected"] is True


def test_dashboard_reports_auto_trade(client):
    client.put(f"{A}/settings", json={"auto_trade": True})
    assert client.get(f"{A}/dashboard").json()["account"]["auto_trade"] is True


def test_dashboard_gateway_down(tmp_path):
    with make_client(tmp_path, ping=lambda: False) as c:
        c.app.state.monitor.check()
        assert c.get(f"{A}/dashboard").json()["gateway"]["connected"] is False


def test_dashboard_buying_power_and_today_change(client):
    from invstr.paper.valuation import snapshot
    from tests.paper.helpers import fx_for
    sid = new_signal(client)
    sym_id = priced(client, sid)
    with db(client) as s:
        snapshot(s, FRI, fx_for(FRI), account_id=1)
        s.commit()
    r = client.post(f"{A}/orders", json={"side": "BUY", "symbol_id": sym_id, "shares": 100,
                                          "order_type": "LIMIT", "limit_price": "40"})
    assert r.status_code == 201, r.text
    a = client.get(f"{A}/dashboard").json()["account"]
    assert a["cad_cash"] == "100000.00" and a["buying_power"]["CAD"] == "96000.00"
    assert a["today_change_cad"] == "0.00"
    client.post(f"{A}/deposit", json={"amount_cad": "500"})
    # a deposit since the last snapshot is not a gain
    assert client.get(f"{A}/dashboard").json()["account"]["today_change_cad"] == "0.00"


def test_signal_rows_carry_sizing_fields(client):
    sid = new_signal(client)
    rows = client.get(f"{A}/dashboard").json()["buy_signals"]
    assert [r["id"] for r in rows] == [sid]
    r = rows[0]
    assert r["suggested_shares"] == "200" and r["max_shares"] == "200"
    assert r["stop_price"] == "45.0000" and r["fundable"] is True
    assert r["unfundable_reason"] is None


def test_order_from_signal_hides_it_in_that_account_only(client):
    sid = new_signal(client)
    sym_id = priced(client, sid)
    b = new_account(client)
    r = client.post(f"{A}/orders", json={"side": "BUY", "symbol_id": sym_id, "shares": 10,
                                          "signal_id": sid})
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["status"] == "PENDING" and o["fill_on"] == MON.isoformat() and o["signal_id"] == sid
    d1 = client.get(f"{A}/dashboard").json()
    assert d1["buy_signals"] == [] and [x["id"] for x in d1["pending_orders"]] == [o["id"]]
    d2 = client.get(f"/api/accounts/{b}/dashboard").json()
    assert [x["id"] for x in d2["buy_signals"]] == [sid] and d2["pending_orders"] == []
    # cancelling in the right account brings the signal back, a wrong account cannot
    assert client.delete(f"/api/accounts/{b}/orders/{o['id']}").status_code == 404
    assert client.delete(f"{A}/orders/{o['id']}").status_code == 204
    assert client.delete(f"{A}/orders/{o['id']}").status_code == 409
    assert client.delete(f"{A}/orders/999").status_code == 404
    assert [x["id"] for x in client.get(f"{A}/dashboard").json()["buy_signals"]] == [sid]


def test_skip_signal_is_per_account(client):
    sid = new_signal(client)
    b = new_account(client)
    r = client.post(f"{A}/signals/{sid}/skip")
    assert r.status_code == 200 and r.json()["status"] == "SKIPPED"
    assert client.post(f"{A}/signals/{sid}/skip").status_code == 409
    assert client.post(f"{A}/signals/999/skip").status_code == 404
    assert client.get(f"{A}/dashboard").json()["buy_signals"] == []
    assert len(client.get(f"/api/accounts/{b}/dashboard").json()["buy_signals"]) == 1


def test_place_order_errors(client):
    sid = new_signal(client)
    sym_id = priced(client, sid)
    ok = {"side": "BUY", "symbol_id": sym_id, "shares": 1}
    assert client.post(f"{A}/orders", json={**ok, "symbol_id": 999}).status_code == 422
    assert client.post(f"{A}/orders", json={**ok, "shares": 0}).status_code == 422
    assert client.post(f"{A}/orders", json={**ok, "order_type": "LIMIT"}).status_code == 422
    assert client.post(f"{A}/orders", json={**ok, "limit_price": "1e40",
                                             "order_type": "LIMIT"}).status_code == 422
    assert client.post(f"{A}/orders", json={**ok, "side": "SELL"}).status_code == 422
    assert client.post(f"{A}/orders", json=ok).status_code == 201


def test_sell_order_then_duplicate_conflicts(client):
    sid = new_signal(client, side="SELL")
    with db(client) as s:
        pos = s.get(Signal, sid)
        pos_id, sym_id = pos.position_id, pos.symbol_id
    body = {"side": "SELL", "symbol_id": sym_id, "shares": 4, "position_id": pos_id,
            "signal_id": sid}
    r = client.post(f"{A}/orders", json=body)
    assert r.status_code == 201 and r.json()["position_id"] == pos_id
    assert r.json()["shares"] == "4"
    assert client.post(f"{A}/orders", json={**body, "signal_id": None}).status_code == 409
    assert client.get(f"{A}/dashboard").json()["sell_signals"] == []


def test_preview_warns_over_risk_but_place_allows(client):
    sid = new_signal(client)
    sym_id = priced(client, sid)
    body = {"side": "BUY", "symbol_id": sym_id, "shares": 500}
    r = client.post(f"{A}/orders/preview", json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["warnings"] == ["over your risk limit (max 200)", "over your concentration limit"]
    assert p["price_basis"] == "50.0000" and p["suggested_shares"] == "200"
    assert p["max_shares"] == "200" and p["stop_price"] == "45.0000"
    assert p["est_cost"] == "25000.00" and p["currency"] == "CAD"
    assert p["convert_cad"] == "0.00" and p["fx_fee_cad"] == "0.00"
    assert p["total_cad"] == "25000.00" and p["buying_power_after_cad"] == "75000.00"
    assert p["holdings"] == []
    # within limits: no warnings
    ok = client.post(f"{A}/orders/preview", json={**body, "shares": 200}).json()
    assert ok["warnings"] == []
    # placing more than the limit is allowed
    assert client.post(f"{A}/orders", json=body).status_code == 201


def test_preview_cash_and_limit_warnings(client):
    sid = new_signal(client)
    sym_id = priced(client, sid)
    client.put(f"{A}/settings", json={"risk_pct": "100", "concentration_pct": "100"})
    p = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 3000}).json()  # 150k > 100k cash
    assert p["warnings"] == ["over your risk limit (max 2000)",
                             "over your concentration limit",
                             "not enough cash for all shares"]
    assert p["buying_power_after_cad"] == "-50000.00"
    fits = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 2000}).json()
    assert fits["warnings"] == [] and fits["buying_power_after_cad"] == "0.00"
    lim = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 10, "order_type": "LIMIT",
        "limit_price": "55"}).json()
    assert lim["price_basis"] == "55.0000" and lim["warnings"] == ["limit is above the last close"]
    under = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 10, "order_type": "LIMIT",
        "limit_price": "45"}).json()
    assert under["warnings"] == []
    # a buy limit reserves cash for the preview too
    client.post(f"{A}/orders", json={"side": "BUY", "symbol_id": sym_id, "shares": 1900,
                                      "order_type": "LIMIT", "limit_price": "50", "tif": "GTC"})
    again = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 1100}).json()
    assert "not enough cash for all shares" in again["warnings"]


def test_preview_fixed_fee_totals(client):
    sym_id = usd_symbol(client)
    assert client.put(f"{A}/settings", json={"fx_fee_kind": "FIXED", "fx_fee_value": "10",
                                              "risk_pct": "100",
                                              "concentration_pct": "100"}).status_code == 200
    p = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 10}).json()
    assert p["currency"] == "USD" and p["est_cost"] == "500.00"
    assert p["convert_cad"] == "700.00" and p["fx_fee_cad"] == "10.00"
    assert p["total_cad"] == "710.00" and p["buying_power_after_cad"] == "99290.00"
    # USD cash already on hand covers part of it: only the shortfall converts
    client.post(f"{A}/convert", json={"from_ccy": "CAD", "to_ccy": "USD", "amount": "100",
                                       "amount_is": "to"})
    q = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 10}).json()
    assert q["convert_cad"] == "560.00" and q["fx_fee_cad"] == "10.00"
    assert q["total_cad"] == "710.00"  # 100 USD on hand (140.00 CAD) + 560 + 10
    assert q["warnings"] == []


def test_preview_pct_fee_and_commission(client):
    sym_id = usd_symbol(client)
    client.put(f"{A}/settings", json={"fx_fee_value": "2", "commission_per_trade": "5",
                                       "risk_pct": "100", "concentration_pct": "100"})
    p = client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 10}).json()
    # need 505 USD -> 707.00 CAD, fee 2% = 14.14
    assert p["convert_cad"] == "707.00" and p["fx_fee_cad"] == "14.14"
    assert p["total_cad"] == "721.14"
    assert p["commission"] == "5.00"
    sell = client.post(f"{A}/orders/preview", json={
        "side": "SELL", "symbol_id": sym_id, "shares": 10}).json()
    assert sell["commission"] == "5.00"


def test_preview_stop_modes_and_holdings(client):
    sid = new_signal(client, side="SELL")
    with db(client) as s:
        sig = s.get(Signal, sid)
        sym_id, pos_id = sig.symbol_id, sig.position_id
    with db(client) as s:
        load_bars(s, s.get(Symbol, sym_id), [bar(FRI, 50.0)])
        s.commit()
    buy = {"side": "BUY", "symbol_id": sym_id, "shares": 5}
    pct = client.post(f"{A}/orders/preview", json={**buy, "stop_mode": "PCT",
                                                    "stop_value": "20"}).json()
    assert pct["stop_price"] == "40.0000"
    price = client.post(f"{A}/orders/preview", json={**buy, "stop_mode": "PRICE",
                                                      "stop_value": "42"}).json()
    assert price["stop_price"] == "42.0000"
    none = client.post(f"{A}/orders/preview", json={**buy, "stop_mode": "NONE"}).json()
    assert none["stop_price"] is None
    above = client.post(f"{A}/orders/preview", json={**buy, "stop_mode": "PRICE",
                                                      "stop_value": "60"}).json()
    assert above["suggested_shares"] is None
    assert [h["id"] for h in pct["holdings"]] == [pos_id]
    assert pct["holdings"][0] == {"id": pos_id, "source": "APP", "direction": "LONG",
                                  "strategy_name": "RSI 30/70", "shares": "10"}
    sell = client.post(f"{A}/orders/preview", json={
        "side": "SELL", "symbol_id": sym_id, "shares": 4, "position_id": pos_id,
        "order_type": "LIMIT", "limit_price": "45"}).json()
    assert sell["warnings"] == ["limit is below the last close"]
    assert sell["est_cost"] == "180.00" and sell["total_cad"] == "-180.00"
    assert sell["suggested_shares"] == "10" and sell["max_shares"] == "10"
    assert client.post(f"/api/accounts/{new_account(client)}/orders/preview",
                       json=buy).json()["holdings"] == []


def test_preview_errors(client):
    assert client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": 999, "shares": 1}).status_code == 404
    sid = new_signal(client)  # symbol with no bars
    sym = cad_symbol_id(client, sid)
    assert client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym, "shares": 1}).status_code == 422
    assert client.post(f"{A}/orders/preview", json={
        "side": "BUY", "symbol_id": sym, "shares": 0}).status_code == 422


def test_set_and_clear_holding_stop(client):
    sid = new_signal(client, side="SELL")  # 10 shares @ 40, stop 36
    priced(client, sid, 50.0)
    with db(client) as s:
        pos_id = s.get(Signal, sid).position_id
    url = f"{A}/positions/{pos_id}/stop"
    r = client.put(url, json={"stop_price": "45"})
    assert r.status_code == 200, r.text
    assert r.json()["stop_price"] == "45.0000"
    [p] = client.get(f"{A}/dashboard").json()["positions"]
    assert p["stop_price"] == "45.0000" and p["id"] == pos_id
    assert client.put(url, json={"stop_price": "50"}).status_code == 422  # = last close
    assert client.put(url, json={"stop_price": "60"}).status_code == 422
    assert client.put(url, json={"stop_price": "0"}).status_code == 422
    assert client.put(url, json={}).status_code == 422
    assert client.get(f"{A}/dashboard").json()["positions"][0]["stop_price"] == "45.0000"
    assert client.put(url, json={"stop_price": None}).status_code == 200
    assert client.get(f"{A}/dashboard").json()["positions"][0]["stop_price"] is None
    b = new_account(client)
    assert client.put(f"/api/accounts/{b}/positions/{pos_id}/stop",
                      json={"stop_price": "45"}).status_code == 404
    assert client.put(f"{A}/positions/999/stop", json={"stop_price": None}).status_code == 404


# --- shorts: ticket preview, stops, value fields --------------------------------------------


def shop(client, close=152.30) -> int:
    with db(client) as s:
        sym = Symbol(ticker="SHOP.TO", currency="CAD", exchange="TSX", name="Shopify")
        s.add(sym)
        s.flush()
        load_bars(s, sym, [bar(FRI, close)])
        s.commit()
        return sym.id


def held_short(client, acc: int, sym_id: int, fees=("0.50", "3.98")) -> int:
    """40 SHOP.TO shorted at 152.30 (50% margin: 9,138 collateral), with borrow fees paid."""
    from tests.paper.helpers import short
    with db(client) as s:
        pos = short(s, s.get(Symbol, sym_id), "40", "152.30", "9138.00", stop="167.53",
                    account_id=acc)
        for f in fees:
            s.add(CashEntry(account_id=acc, date=FRI, currency="CAD", amount=-Decimal(f),
                            kind="BORROW_FEE", position_id=pos.id))
        s.commit()
        return pos.id


def test_preview_short_numbers(client):
    sym_id = shop(client)
    acc = new_account(client, cash="25000")
    url = f"/api/accounts/{acc}"
    client.put(f"{url}/settings", json={"short_enabled": True})
    p = client.post(f"{url}/orders/preview", json={
        "side": "SHORT", "symbol_id": sym_id, "shares": 40}).json()
    sh = p["short"]
    assert sh["proceeds"] == "6092.00" and sh["margin"] == "3046.00"
    assert sh["borrow_fee_day"] == "0.50"
    assert sh["loss_if_stopped_cad"] == "609.20"
    assert sh["loss_if_stopped_pct"] == "2.4"  # of the 25,000 account value
    assert sh["stop_price"] == "167.5300" and p["stop_price"] == "167.5300"
    assert sh["buying_power_after_cad"] == "21954.00"  # 25,000 less the margin
    assert p["total_cad"] == "3046.00" and p["buying_power_after_cad"] == "21954.00"
    assert sh["max_shares"] == p["max_shares"]
    assert "shorting is off for this account" not in p["warnings"]
    assert "over the short cap" not in p["warnings"]
    # 30% of 25,000 leaves room for 49 shares
    big = client.post(f"{url}/orders/preview", json={
        "side": "SHORT", "symbol_id": sym_id, "shares": 60}).json()
    assert "over the short cap" in big["warnings"]
    # a 5% cap (room for 8) below the risk limit (16): the risk warning shows the ticket's max
    client.put(f"{url}/settings", json={"max_short_pct": "5"})
    capped = client.post(f"{url}/orders/preview", json={
        "side": "SHORT", "symbol_id": sym_id, "shares": 40}).json()
    assert capped["max_shares"] == "8"
    assert {"over your risk limit (max 8)", "over the short cap"} <= set(capped["warnings"])
    client.put(f"{url}/settings", json={"risk_pct": "100", "concentration_pct": "100",
                                        "max_short_pct": "30"})
    assert client.post(f"{url}/orders/preview", json={
        "side": "SHORT", "symbol_id": sym_id, "shares": 1}).json()["short"]["max_shares"] == "49"
    client.put(f"{url}/settings", json={"short_enabled": False})
    off = client.post(f"{url}/orders/preview", json={
        "side": "SHORT", "symbol_id": sym_id, "shares": 40}).json()
    assert "shorting is off for this account" in off["warnings"]
    assert "short" not in client.post(f"{url}/orders/preview", json={
        "side": "BUY", "symbol_id": sym_id, "shares": 1}).json()


def test_preview_cover_profit(client):
    sym_id = shop(client, close=141.10)
    acc = new_account(client, cash="25000")
    url = f"/api/accounts/{acc}"
    client.put(f"{url}/settings", json={"commission_per_trade": "1"})
    pos_id = held_short(client, acc, sym_id)
    body = {"side": "COVER", "symbol_id": sym_id, "shares": 40, "position_id": pos_id,
            "order_type": "LIMIT", "limit_price": "138", "tif": "GTC"}
    p = client.post(f"{url}/orders/preview", json=body).json()
    assert p["cover"] == {"cost": "5520.00", "borrow_fees_paid": "4.48", "commission": "1.00",
                          "profit": "566.52"}
    assert p["max_shares"] == "40" and p["warnings"] == []
    assert [(h["id"], h["direction"]) for h in p["holdings"]] == [(pos_id, "SHORT")]
    assert p["total_cad"] == "5521.00"
    # 25,000 + 6,092 proceeds − 9,138 locked − 4.48 fees, then +9,138 released − 5,521
    assert Decimal(p["buying_power_after_cad"]) == Decimal("21949.52") + Decimal("3617.00")
    high = client.post(f"{url}/orders/preview", json={**body, "limit_price": "145"}).json()
    assert high["warnings"] == ["limit is above the last close"]


def test_set_stop_short_below_close_422(client):
    sym_id = shop(client, close=141.10)
    acc = new_account(client, cash="25000")
    pos_id = held_short(client, acc, sym_id)
    url = f"/api/accounts/{acc}/positions/{pos_id}/stop"
    for bad in ("140", "141.10"):
        r = client.put(url, json={"stop_price": bad})
        assert r.status_code == 422 and r.json()["detail"] == "a short's stop must be above the last close"
    r = client.put(url, json={"stop_price": "150"})
    assert r.status_code == 200, r.text
    assert r.json()["stop_price"] == "150.0000"


def test_dashboard_short_fields(client):
    sym_id = shop(client, close=141.10)
    acc = new_account(client, cash="25000")
    held_short(client, acc, sym_id, fees=())
    a = client.get(f"/api/accounts/{acc}/dashboard").json()["account"]
    assert a["short_cad"] == "-5644.00" and a["long_cad"] == "0.00"
    assert a["collateral_cad"] == "9138.00"
    # 25,000 + 6,092 proceeds, less the 9,138 locked
    assert a["cad_cash"] == "21954.00" and a["buying_power"]["CAD"] == "21954.00"
    assert a["total_cad"] == "25448.00"
    plain = client.get(f"{A}/dashboard").json()["account"]
    assert plain["short_cad"] == plain["collateral_cad"] == plain["long_cad"] == "0.00"


def test_dashboard_position_fields(client):
    new_signal(client, side="SELL")
    with db(client) as s:
        sym = s.scalar(select(Symbol))
        load_bars(s, sym, [bar(FRI, 50.0)])
        imp = Position(account_id=1, strategy_id=None, symbol_id=sym.id, shares=3,
                       avg_cost=Decimal(20), stop_price=None, opened_on=FRI,
                       status="OPEN", source="IMPORT")
        s.add(imp)
        s.commit()
    rows = {p["source"]: p for p in client.get(f"{A}/dashboard").json()["positions"]}
    app, imported = rows["APP"], rows["IMPORT"]
    assert app["strategy_name"] == "RSI 30/70" and app["stop_price"] == "36.0000"
    assert app["shares"] == "10" and app["avg_cost"] == "40.0000"
    assert app["last_price"] == "50.0000" and app["market_value"] == "500.00"
    assert app["unrealized_pnl"] == "100.00"
    assert imported["strategy_name"] is None and imported["stop_price"] is None
    b = new_account(client)
    assert client.get(f"/api/accounts/{b}/dashboard").json()["positions"] == []


def test_sell_signal_has_shares_and_pnl(client):
    new_signal(client, side="SELL")
    with db(client) as s:
        sym = s.scalar(select(Symbol))
        load_bars(s, sym, [bar(FRI, 50.0)])
        s.commit()
    row = client.get(f"{A}/dashboard").json()["sell_signals"][0]
    assert row["shares"] == "10" and row["unrealized_pnl"] == "100.00"
    assert row["suggested_shares"] == "10" and row["max_shares"] == "10"
    assert row["ticker"] == "AAA" and row["strategy_name"] == "RSI 30/70"


def test_recent_closed_lists_recent_sells_of_this_account(client):
    new_signal(client, side="SELL")
    with db(client) as s:
        pos_id = s.scalar(select(Position.id))
        for d, reason in [(date(2026, 11, 19), "STOP"), (date(2026, 11, 1), "STOP"),
                          (date(2026, 11, 19), "SIGNAL")]:
            s.add(Trade(position_id=pos_id, side="SELL", shares=1, price=Decimal(1),
                        currency="CAD", fill_date=d, reason=reason))
        s.commit()
    got = client.get(f"{A}/dashboard").json()["recent_closed"]
    assert sorted(t["reason"] for t in got) == ["SIGNAL", "STOP"]
    assert got[0]["ticker"] == "AAA"
    b = new_account(client)
    assert client.get(f"/api/accounts/{b}/dashboard").json()["recent_closed"] == []


def test_deposit_is_scoped_and_ledger_too(client):
    b = new_account(client)
    r = client.post(f"/api/accounts/{b}/deposit", json={"amount_cad": "250.005"})
    assert r.status_code == 200 and r.json()["CAD"] == "50250.01"
    a = client.get(f"/api/accounts/{b}/dashboard").json()["account"]
    assert a["cad_cash"] == "50250.01" and a["total_cad"] == "50250.01"
    assert client.get(f"{A}/dashboard").json()["account"]["cad_cash"] == "100000.00"
    led_b = client.get(f"/api/accounts/{b}/ledger").json()
    assert {r["kind"] for r in led_b} == {"DEPOSIT"} and len(led_b) == 2
    assert len(client.get(f"{A}/ledger").json()) == 1


@pytest.mark.parametrize("amt", ["0", "-5", "NaN", "Infinity", "0.001", "abc"])
def test_deposit_rejects_bad_amounts(client, amt):
    assert client.post(f"{A}/deposit", json={"amount_cad": amt}).status_code == 422


def test_convert_needs_rate_then_uses_account_fee(tmp_path):
    with make_client(tmp_path) as c:
        body = {"from_ccy": "CAD", "to_ccy": "USD", "amount": "1000", "amount_is": "from"}
        assert c.post(f"{A}/convert", json=body).status_code == 400  # no rate yet
        with db(c) as s:
            s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="t"))
            s.commit()
        r = c.post(f"{A}/convert", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["CAD"] == "98985.00" and r.json()["USD"] == "714.29"
        big = {**body, "amount": "999999"}
        assert c.post(f"{A}/convert", json=big).status_code == 400
        same = {**body, "to_ccy": "CAD"}
        assert c.post(f"{A}/convert", json=same).status_code == 422
        assert c.get(f"{A}/dashboard").json()["account"]["fx_fees_cad"] == "15.00"
        c.put(f"{A}/settings", json={"fx_fee_kind": "FIXED", "fx_fee_value": "7"})
        c.post(f"{A}/convert", json=body)
        assert c.get(f"{A}/dashboard").json()["account"]["fx_fees_cad"] == "22.00"
        led = c.get(f"{A}/ledger?limit=3").json()
        assert len(led) == 3 and led[0]["type"] == "cash"


def test_ledger_and_history_ranges(client):
    from invstr.paper.valuation import snapshot
    from tests.paper.helpers import fx_for
    sid = new_signal(client, side="SELL")
    client.post(f"{A}/orders", json={"side": "SELL", "symbol_id": cad_symbol_id(client, sid),
                                      "shares": 1, "position_id": 1})
    led = client.get(f"{A}/ledger").json()
    assert {r["type"] for r in led} == {"cash"}  # no fills until the next run
    # before any snapshot: the starting point (the deposit, the day before it) and today live
    assert client.get(f"{A}/history").json() == [
        {"date": "2026-11-19", "total_cad": "100000.00"}, {"date": "2026-11-21", "total_cad": "100000.00"}]
    with db(client) as s:
        for d in (date(2026, 1, 5), date(2026, 10, 20), date(2026, 11, 18), FRI):
            snapshot(s, d, fx_for(d), account_id=1)
        s.commit()
    def dates(rng):
        return [r["date"] for r in client.get(f"{A}/history", params={"range": rng}).json()]
    # today (Saturday the 21st) has no snapshot: a live point ends every range
    assert dates("ALL") == ["2026-01-05", "2026-10-20", "2026-11-18", "2026-11-20", "2026-11-21"]
    assert dates("1W") == ["2026-11-18", "2026-11-20", "2026-11-21"]
    assert dates("1M") == ["2026-11-18", "2026-11-20", "2026-11-21"]
    assert dates("3M") == ["2026-10-20", "2026-11-18", "2026-11-20", "2026-11-21"]
    assert dates("1Y") == dates("ALL")
    row = client.get(f"{A}/history").json()[-1]
    assert set(row) == {"date", "total_cad"} and row["total_cad"] == "100000.00"
    assert client.get(f"{A}/history", params={"range": "5Y"}).status_code == 422
    b = new_account(client)
    assert [r["date"] for r in client.get(f"/api/accounts/{b}/history").json()] == ["2026-11-20", "2026-11-21"]


def test_settings_get_put(client):
    s = client.get("/api/settings").json()
    assert s == {"relogin_weekday": 6, "starting_cash_cad": "100000", "theme": "auto"}
    r = client.put("/api/settings", json={"starting_cash_cad": "5000", "relogin_weekday": 3})
    assert r.status_code == 200 and r.json()["starting_cash_cad"] == "5000"
    assert client.app.state.monitor.relogin_weekday == 3
    assert client.get("/api/settings").json()["relogin_weekday"] == 3


def test_settings_theme_validated(client):
    assert client.put("/api/settings", json={"theme": "neon"}).status_code == 422
    assert client.get("/api/settings").json()["theme"] == "auto"
    r = client.put("/api/settings", json={"theme": "dark"})
    assert r.status_code == 200 and r.json()["theme"] == "dark"
    assert client.get("/api/settings").json()["theme"] == "dark"


@pytest.mark.parametrize("body", [{"relogin_weekday": 9}, {"starting_cash_cad": "0"},
                                  {"starting_cash_cad": "NaN"}, {"risk_pct": "2"},
                                  {"bogus": 1}])
def test_settings_invalid_is_422(client, body):
    assert client.put("/api/settings", json=body).status_code == 422


def test_full_flow_run_then_buy_signal(tmp_path):
    now = datetime.combine(D_LAST, time(18), tzinfo=TORONTO)
    src = FakeSource("fake", bars={"AAA": make_bars(START, FALL)}, fx=_fx())
    with make_client(tmp_path, now=now, sources=[src]) as c:
        wid = c.get("/api/watchlists").json()[0]["id"]
        c.post(f"/api/watchlists/{wid}/items", json={"ticker": "AAA", "currency": "CAD"})
        b = new_account(c, "Second", "10000")
        assert c.post("/api/runs").status_code == 202
        c.app.state.run_thread.join(timeout=60)
        d = c.get(f"{A}/dashboard").json()
        assert d["last_run"]["status"] == "OK" and d["last_run"]["market_date"] == D_LAST.isoformat()
        assert d["last_run"]["sources"]
        assert c.get("/api/status").json()["notifications"] == []
        assert len(d["buy_signals"]) == 1
        sig = d["buy_signals"][0]
        assert sig["ticker"] == "AAA" and sig["fundable"] is True and sig["side"] == "BUY"
        assert Decimal(sig["suggested_shares"]) > 0 and sig["late"] is False
        assert d["account"]["change_pct"] == "0.00"
        with db(c) as s:  # the run snapshotted each account once
            assert sorted(s.scalars(select(AccountSnapshot.account_id))) == sorted([1, b])


def test_money_is_never_a_float(client):
    new_signal(client)
    d = client.get(f"{A}/dashboard").json()
    assert isinstance(d["account"]["total_cad"], str)
    assert isinstance(d["account"]["buying_power"]["CAD"], str)
    assert isinstance(d["buy_signals"][0]["close"], str)
    assert isinstance(d["buy_signals"][0]["stop_price"], str)
    assert isinstance(client.get("/api/accounts").json()[0]["total_cad"], str)


@pytest.mark.parametrize("path,body", [
    ("/deposit", {"amount_cad": "1e40"}),
    ("/convert", {"from_ccy": "CAD", "to_ccy": "USD", "amount": "1e40"}),
])
def test_huge_amounts_are_422(client, path, body):
    assert client.post(f"{A}{path}", json=body).status_code == 422
    assert client.post("/api/accounts", json={"name": "H", "starting_cash_cad": "1e40"}
                       ).status_code == 422


def test_sell_signal_hidden_once_position_closed(client):  # F3
    sid = new_signal(client, side="SELL")
    assert [r["id"] for r in client.get(f"{A}/dashboard").json()["sell_signals"]] == [sid]
    with db(client) as s:
        pos = s.get(Position, s.get(Signal, sid).position_id)
        pos.status = "CLOSED"
        pos.closed_on = FRI
        s.commit()
    assert client.get(f"{A}/dashboard").json()["sell_signals"] == []


def test_stop_out_removes_sell_signal_from_dashboard(client):  # F3
    from invstr.paper.stops import process_stops

    sid = new_signal(client, side="SELL")  # 10 shares @ 40, stop 36
    with db(client) as s:
        sym_id = s.get(Signal, sid).symbol_id
        load_bars(s, s.get(Symbol, sym_id), [bar(FRI, 40.0), bar(MON, 37.0, low=35.0)])
        process_stops(s, MON, account_id=1)
        s.commit()
    assert client.get(f"{A}/dashboard").json()["sell_signals"] == []


def test_signal_rows_carry_run_days_ago(client):  # F4
    new_signal(client)  # run_date FRI
    assert client.get(f"{A}/dashboard").json()["buy_signals"][0]["run_days_ago"] is None
    with db(client) as s:
        s.add(Run(market_date=date(2026, 11, 24), started_at=datetime(2026, 11, 24, 22),
                  status="OK"))
        s.commit()
    assert client.get(f"{A}/dashboard").json()["buy_signals"][0]["run_days_ago"] == 2


def test_stale_fx_judged_against_latest_session(client):  # M6: SAT noon, session FRI
    with db(client) as s:
        s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="fake"))
        s.commit()
    assert client.get(f"{A}/dashboard").json()["account"]["stale_fx"] is False


def test_fx_older_than_latest_session_is_stale(client):  # M6
    with db(client) as s:
        s.add(FxRate(date=date(2026, 11, 19), usd_cad=Decimal("1.40"), source="fake"))
        s.commit()
    a = client.get(f"{A}/dashboard").json()["account"]
    assert a["stale_fx"] is True and a["usd_cad"] == "1.40"


def test_signal_rows_carry_unfundable_reason(client):  # M7
    new_signal(client, close="50.0000")
    new_signal(client, ticker="PRICY", close="20000.0000")  # one share > 10% cap
    rows = {r["ticker"]: r for r in client.get(f"{A}/dashboard").json()["buy_signals"]}
    assert rows["AAA"]["fundable"] is True and rows["AAA"]["unfundable_reason"] is None
    # Whole shares: not even one share fits the 10,000 cap.
    assert rows["PRICY"]["fundable"] is False and rows["PRICY"]["suggested_shares"] == "0"


def test_first_run_snapshot_includes_starting_cash(tmp_path):  # M8
    src = FakeSource("fake", bars={"AAA": make_bars(START, FALL)}, fx=_fx())
    with make_client(tmp_path, sources=[src]) as c:
        assert c.get(f"{A}/ledger").json()[0]["date"] == FRI.isoformat()
        with db(c) as s:
            daily_run.run_day(s, FRI, [src], late=False)
        by_day = {r["date"]: r["total_cad"] for r in c.get(f"{A}/history").json()}
        assert by_day[FRI.isoformat()] == "100000.00"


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


def test_runs_list_and_notifications_use_latest_attempt_per_day(client):
    with db(client) as s:
        t = datetime(2026, 11, 20, 22, 0)
        s.add(Run(market_date=FRI, started_at=t, status="FAILED", message="boom"))
        s.commit()
    d = client.get("/api/accounts/1/dashboard").json()
    assert d["last_run"]["status"] == "FAILED" and d["last_run"]["started_at"].endswith("Z")
    [n] = client.get("/api/status").json()["notifications"]
    assert n["key"] == "failed:2026-11-20" and n["detail"] == "boom"
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=t, status="OK"))
        s.commit()
    d = client.get("/api/accounts/1/dashboard").json()
    assert d["last_run"]["status"] == "OK"
    assert client.get("/api/status").json()["notifications"] == []
    runs = client.get("/api/runs?limit=1").json()
    assert len(runs) == 1 and runs[0]["status"] == "OK"


def test_runs_partial_reported_as_notification(client):
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="PARTIAL",
                  message="stale FX rate from 2026-11-18"))
        s.commit()
    [n] = client.get("/api/status").json()["notifications"]
    assert n["key"] == "fx:2026-11-20" and "18 Nov" in n["title"]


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


def test_notifications_report_missed_days_after_app_start(client):
    with db(client) as s:
        # the app started Monday 16 Nov: that day ran, Tue-Fri never did
        s.add(Run(market_date=date(2026, 11, 16), started_at=datetime(2026, 11, 17), status="OK"))
        s.commit()
    [n] = client.get("/api/status").json()["notifications"]
    assert n["key"] == "missed:2026-11-17:2026-11-20"
    assert n["title"] == "Prices weren't updated for 17–20 Nov"


def test_notifications_report_late_catch_up(client):
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 21), status="OK", late=True))
        s.commit()
    assert [n["key"] for n in client.get("/api/status").json()["notifications"]] == [
        "late:2026-11-20:2026-11-20"]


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

        def read_portfolio(self, code):
            return None

    monkeypatch.setattr(app_mod, "IbkrSource", Spy)
    config = Config(db_path=str(tmp_path / "ids.db"), data_sources=["ibkr"], ib_client_id=17)
    app = create_app(config, start_jobs=False, clock=lambda: SAT)
    assert sorted(seen) == [17, 18, 19, 20] and len(set(seen)) == 4
    # run source gets the configured id
    assert app.state.sources[0].client_id == 17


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
        d = c.get("/api/accounts/1/dashboard").json()
        assert d["gateway"] is None and d["ibkr_enabled"] is False
        assert c.get("/api/symbols/search", params={"q": "shop"}).json()[0]["ticker"] == "SHOP"
        r = c.put("/api/settings", json={"relogin_weekday": 2})
        assert r.status_code == 200


def _holdings_body(sid, replace=False, shares=10):
    return {"rows": [{"symbol_id": sid, "shares": shares, "avg_cost": "10"}],
            "cash": {"CAD": "100", "USD": "0"}, "replace": replace}


def test_import_endpoint_409_when_not_empty(client):
    sid = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 10)])
        s.commit()
    acc = client.post("/api/accounts", json={"name": "Empty"}).json()["id"]
    url = f"/api/accounts/{acc}/import"
    assert client.post(url, json=_holdings_body(sid)).status_code == 200
    r = client.post(url, json=_holdings_body(sid))
    assert r.status_code == 409 and r.json()["detail"] == "account is not empty; confirm re-import"
    assert client.post(url, json=_holdings_body(sid, replace=True)).status_code == 200
    assert client.post(url, json=_holdings_body(9999, replace=True)).status_code == 422
    with db(client) as s:
        assert len(s.scalars(select(Position).where(
            Position.status == "OPEN", Position.account_id == acc)).all()) == 1


def new_symbol_id(client, ticker="IMP", ccy="CAD") -> int:
    with db(client) as s:
        sym = Symbol(ticker=ticker, currency=ccy, exchange="", name=ticker)
        s.add(sym)
        s.commit()
        return sym.id


def test_import_preview_and_ibkr_endpoints(tmp_path):
    from invstr.data.ibkr import IbkrPortfolio, UnknownIbkrAccount
    from invstr.paper.imports import ImportRow

    def reader(code):
        if code is None:
            return IbkrPortfolio(["U1", "U2"])
        return IbkrPortfolio(["U1", "U2"], [ImportRow("IMP", "", "CAD", Decimal("2.5"), Decimal(4))],
                             {"CAD": Decimal(7), "USD": Decimal(0)})

    config = Config(db_path=str(tmp_path / "i.db"), data_sources=["ibkr"])
    app = create_app(config, sources=[], start_jobs=False, clock=lambda: SAT,
                     gateway_ping=lambda: True, portfolio_reader=reader)
    with TestClient(app) as c:
        new_symbol_id(c)
        r = c.post(f"{A}/import/preview", json={"csv": "ticker,exchange,currency,shares,avg_cost\nimp,,CAD,2.5,4\n"})
        assert r.json()[0]["status"] == "OK" and r.json()[0]["shares"] == "2.5000"
        assert c.post(f"{A}/import/preview", json={"csv": "x\n"}).status_code == 422
        assert c.post(f"{A}/import/preview", json={}).status_code == 422
        r = c.post(f"{A}/import/ibkr", json={}).json()
        assert r["accounts"] == ["U1", "U2"] and r["preview"] == []
        r = c.post(f"{A}/import/ibkr", json={"account_code": "U2"}).json()
        assert r["preview"][0]["status"] == "OK" and r["cash"]["CAD"] == "7"

    def down(code):
        raise SourceUnavailable("x")

    def unknown(code):
        raise UnknownIbkrAccount("unknown IBKR account ZZ")

    app = create_app(config, sources=[], start_jobs=False, clock=lambda: SAT,
                     gateway_ping=lambda: True, portfolio_reader=down)
    with TestClient(app) as c:
        assert c.post(f"{A}/import/ibkr", json={}).status_code == 503

    app = create_app(config, sources=[], start_jobs=False, clock=lambda: SAT,
                     gateway_ping=lambda: True, portfolio_reader=unknown)
    with TestClient(app) as c:
        r = c.post(f"{A}/import/ibkr", json={"account_code": "ZZ"})
        assert (r.status_code, r.json()["detail"]) == (422, "unknown IBKR account ZZ")

    off = Config(db_path=str(tmp_path / "o.db"), data_sources=["yahoo"])
    with TestClient(create_app(off, sources=[], start_jobs=False, clock=lambda: SAT)) as c:
        r = c.post(f"{A}/import/ibkr", json={})
        assert (r.status_code, r.json()["detail"]) == (409, "IBKR not enabled")


def test_since_start_excludes_deposits(client):
    a = client.get(f"{A}/dashboard").json()["account"]
    assert a["since_start_cad"] == "0.00"
    client.post(f"{A}/deposit", json={"amount_cad": "500"})
    a = client.get(f"{A}/dashboard").json()["account"]
    assert a["total_cad"] == "100500.00" and a["since_start_cad"] == "0.00"


def test_signal_indicator_label_and_exchange(client):
    new_signal(client)
    with db(client) as s:
        st = s.scalar(select(Strategy))
        assert client.get(f"{A}/dashboard").json()["buy_signals"][0]["indicator_label"] == "RSI"
        d = dict(st.definition)
        d["buy_all"] = [{**d["buy_all"][0],
                         "left": {"kind": "indicator", "indicator": "sma", "params": {"period": 50}}}]
        st.definition = d
        s.commit()
    row = client.get(f"{A}/dashboard").json()["buy_signals"][0]
    assert row["indicator_label"] == "SMA 50" and row["exchange"] == ""
    with db(client) as s:
        st = s.scalar(select(Strategy))
        d = dict(st.definition)
        d["buy_all"] = [{**d["buy_all"][0], "left": {"kind": "indicator", "indicator": "close"}}]
        st.definition = d
        s.commit()
    assert client.get(f"{A}/dashboard").json()["buy_signals"][0]["indicator_label"] == "Close"


def test_position_rows_carry_exchange(client):
    new_signal(client, side="SELL")
    pos = client.get(f"{A}/dashboard").json()["positions"]
    assert pos and pos[0]["exchange"] == ""


# --- final review fixes -------------------------------------------------------------------


def _flat_source(ticker="NEW", close=80.0) -> FakeSource:
    return FakeSource("fake", bars={ticker: make_bars(date(2026, 11, 2), [close] * 16)})


def _import_new(c, sid, shares=100, avg="50", cash_="1000"):
    acc = c.post("/api/accounts", json={"name": "Real"}).json()["id"]
    r = c.post(f"/api/accounts/{acc}/import", json={
        "rows": [{"symbol_id": sid, "shares": shares, "avg_cost": avg}],
        "cash": {"CAD": cash_, "USD": "0"}})
    return acc, r


def test_import_backfills_bars_so_twr_does_not_jump(tmp_path):  # Critical 1
    from invstr.models import AccountFlow
    from invstr.paper.valuation import snapshot, twr
    from tests.paper.helpers import fx_for

    src = _flat_source()
    with make_client(tmp_path, sources=[src]) as c:
        sid = new_symbol_id(c, "NEW")
        with db(c) as s:
            s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="t"))
            s.commit()
        acc, r = _import_new(c, sid)
        assert r.status_code == 200, r.text
        with db(c) as s:
            flow = s.scalar(select(AccountFlow).where(AccountFlow.account_id == acc))
            assert flow.amount_cad == Decimal("8000.00")  # market price, not avg_cost
            snapshot(s, MON, fx_for(MON), account_id=acc)  # the next run, market flat
            assert twr(s, date(2026, 11, 1), MON, account_id=acc) == 0
        a = c.get(f"/api/accounts/{acc}/dashboard").json()["account"]
        assert a["since_start_cad"] == "0.00"


def test_import_409_while_a_run_holds_the_lock(tmp_path):  # Critical 1
    with make_client(tmp_path, sources=[_flat_source()]) as c:
        sid = new_symbol_id(c, "NEW")
        assert daily_run.RUN_LOCK.acquire()
        try:
            _, r = _import_new(c, sid)
        finally:
            daily_run.RUN_LOCK.release()
        assert (r.status_code, r.json()["detail"]) == (
            409, "a daily run is in progress, try again shortly")


def test_import_422_names_symbols_without_price_data(tmp_path):  # Critical 1
    with make_client(tmp_path, sources=[_flat_source()]) as c:
        a, b = new_symbol_id(c, "ZZZ"), new_symbol_id(c, "YYY")
        acc = c.post("/api/accounts", json={"name": "Real"}).json()["id"]
        r = c.post(f"/api/accounts/{acc}/import", json={
            "rows": [{"symbol_id": a, "shares": 1, "avg_cost": "5"},
                     {"symbol_id": b, "shares": 1, "avg_cost": "5"}]})
        assert (r.status_code, r.json()["detail"]) == (422, "no price data for: ZZZ, YYY")
        with db(c) as s:
            assert s.scalar(select(Position).where(Position.account_id == acc)) is None


def test_new_symbol_gets_bars_in_the_background(tmp_path):  # Important 1b
    src = _flat_source("SHOP")
    with make_client(tmp_path, sources=[src]) as c:
        r = c.post("/api/symbols", json={"ticker": "SHOP", "currency": "CAD"})
        assert r.status_code == 201
        c.app.state.backfill_thread.join(5)
        sid = r.json()["id"]
        with db(c) as s:
            from invstr.data.store import last_close_on_or_before
            assert last_close_on_or_before(s, sid, FRI).date == FRI
        # the ticket preview now has a price
        p = c.post(f"{A}/orders/preview", json={"symbol_id": sid, "side": "BUY", "shares": 1,
                                               "order_type": "MARKET"})
        assert p.status_code == 200, p.text
        # an existing symbol starts no fetch
        c.app.state.backfill_thread = None
        assert c.post("/api/symbols", json={"ticker": "SHOP", "currency": "CAD"}).status_code == 200
        assert c.app.state.backfill_thread is None


def test_new_symbol_backfill_skips_while_a_run_holds_the_lock(tmp_path):  # Important 1b
    src = _flat_source("SHOP")
    with make_client(tmp_path, sources=[src]) as c:
        assert daily_run.RUN_LOCK.acquire()
        try:
            r = c.post("/api/symbols", json={"ticker": "SHOP", "currency": "CAD"})
            c.app.state.backfill_thread.join(5)
        finally:
            daily_run.RUN_LOCK.release()
        assert r.status_code == 201 and src.calls == []


def test_preview_without_price_says_it_is_being_fetched(client):  # Important 1c
    sid = new_symbol_id(client, "NOPX")
    r = client.post(f"{A}/orders/preview", json={"symbol_id": sid, "side": "BUY", "shares": 1,
                                                 "order_type": "MARKET"})
    assert (r.status_code, r.json()["detail"]) == (
        422, "prices are being fetched; try again in a moment")


def test_import_preview_accepts_symbol_id_per_row(client):  # Important 3
    sid = new_symbol_id(client, "BRK.B", "USD")
    rows = [{"ticker": "BRK B", "currency": "USD", "shares": "2", "avg_cost": "300",
             "symbol_id": sid}]
    r = client.post(f"{A}/import/preview", json={"rows": rows})
    assert r.status_code == 200, r.text
    [p] = r.json()
    assert (p["status"], p["symbol_id"], p["row"]["ticker"]) == ("OK", sid, "BRK.B")
    rows[0]["symbol_id"] = 9999
    r = client.post(f"{A}/import/preview", json={"rows": rows})
    assert (r.status_code, r.json()["detail"]) == (422, "unknown symbol_id")


def test_ledger_lists_import_and_reimport_flows(client):  # Important 6
    sid = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 12)])
        s.commit()
    acc = client.post("/api/accounts", json={"name": "Real"}).json()["id"]
    url = f"/api/accounts/{acc}/import"
    assert client.post(url, json=_holdings_body(sid)).status_code == 200
    assert client.post(url, json=_holdings_body(sid, replace=True, shares=5)).status_code == 200
    flows = [r for r in client.get(f"/api/accounts/{acc}/ledger").json() if r["type"] == "flow"]
    assert [(r["kind"], r["amount_cad"], r["date"]) for r in flows] == [
        ("IMPORT", "60.00", "2026-11-21"), ("REIMPORT", "-120.00", "2026-11-21"),
        ("IMPORT", "120.00", "2026-11-21")]
    assert flows[0]["note"] == "imported holdings"
    assert client.get(f"{A}/ledger").json() == [
        r for r in client.get(f"{A}/ledger").json() if r["type"] != "flow"]


def test_dashboard_change_pct_matches_accounts_list(tmp_path):  # Minor 3
    from invstr.paper.valuation import snapshot
    from tests.paper.helpers import fx_for

    mon_noon = datetime(2026, 11, 23, 12, 0, tzinfo=TORONTO)  # latest session FRI
    with make_client(tmp_path, now=mon_noon) as c:
        with db(c) as s:
            sym = Symbol(ticker="AAA", currency="CAD", exchange="", name="AAA")
            s.add(sym)
            s.flush()
            hold(s, sym, 100, "40", on=FRI)
            load_bars(s, sym, [bar(FRI, 40)])
            snapshot(s, FRI, fx_for(FRI), account_id=1)
            load_bars(s, sym, [bar(FRI, 40), bar(MON, 50)])  # today's price, no snapshot yet
            s.commit()
        header = c.get(f"{A}/dashboard").json()["account"]["change_pct"]
        listed = next(r for r in c.get("/api/accounts").json() if r["id"] == 1)["change_pct"]
        assert header == listed == "1.00"  # 1000 on 100000


def test_status_reports_gateway_last_run_and_notifications(client):
    st = client.get("/api/status").json()
    assert st["ibkr_enabled"] is True
    assert st["gateway"] is None  # not checked yet; status never pings
    assert st["last_run"] is None and st["running"] is False
    assert [n["key"] for n in st["notifications"]] == ["missed:2026-11-20:2026-11-20"]
    assert st["dismissed"] == [] and "problems" not in st
    client.app.state.monitor.check()
    assert client.get("/api/status").json()["gateway"]["connected"] is True


def test_status_yahoo_only_has_no_gateway(tmp_path):
    config = Config(db_path=str(tmp_path / "y.db"), data_sources=["yahoo"])
    with TestClient(create_app(config, sources=[], start_jobs=False, clock=lambda: SAT)) as c:
        st = c.get("/api/status").json()
        assert st["ibkr_enabled"] is False and st["gateway"] is None


WS_HEAD = ("effective_date,effective_time,settlement_date,account_id,account_name,account_type,"
           "activity_type,activity_sub_type,description,direction,symbol,name,currency,quantity,"
           "unit_price,commission,net_cash_amount\n")


def test_wealthsimple_import_asks_for_the_account_then_previews(client):
    with db(client) as s:
        s.add(Symbol(ticker="NVDA", currency="USD", exchange="NASDAQ", name="NVIDIA"))
        s.commit()
    text = (WS_HEAD
            + "2026-11-01,0,,T1CAD,TFSA,TFSA,MoneyMovement,EFT,Deposit,,,,CAD,5000,,,5000\n"
            + '2026-11-19,0,,N1CAD,Non-registered,Non-registered,Trade,BUY,"NVDA: Bought, FX Rate: 1.5",'
              "LONG,NVDA,NVIDIA,CAD,10.5,300,0,-3150\n")
    r = client.post(f"{A}/import/wealthsimple", json={"csv": text}).json()
    assert r["accounts"] == [{"key": "N1", "label": "Non-registered (…N1)"},
                             {"key": "T1", "label": "TFSA (…T1)"}]
    assert r["preview"] == [] and r["account"] is None
    r = client.post(f"{A}/import/wealthsimple", json={"csv": text, "account": "N1"}).json()
    assert r["account"] == "N1" and r["cash"] == {"CAD": "-3150.00", "USD": "0.00"}
    [p] = r["preview"]
    assert p["status"] == "OK" and p["shares"] == "10.5000" and p["row"]["avg_cost"] == "200.0000"
    assert p["row"]["currency"] == "USD" and p["symbol_id"] is not None


def test_wealthsimple_import_single_account_and_errors(client):
    text = WS_HEAD + "2026-11-01,0,,T1CAD,TFSA,TFSA,MoneyMovement,EFT,Deposit,,,,CAD,5000,,,5000\n"
    r = client.post(f"{A}/import/wealthsimple", json={"csv": text}).json()
    assert r["account"] == "T1" and r["cash"]["CAD"] == "5000.00" and r["preview"] == []
    assert client.post(f"{A}/import/wealthsimple", json={"csv": text, "account": "ZZ"}).status_code == 422
    assert client.post(f"{A}/import/wealthsimple", json={"csv": "ticker\n"}).status_code == 422


def _ws_file():
    return (WS_HEAD
            + "2026-11-01,0,,T1CAD,TFSA,TFSA,MoneyMovement,EFT,Deposit,,,,CAD,500,,,500\n"
            + "2026-11-02,0,,T1CAD,TFSA,TFSA,Trade,BUY,IMP bought,LONG,IMP,Imp,CAD,10,10,0,-100\n"
            + "2026-11-01,0,,N1CAD,Non-registered,Non-registered,MoneyMovement,EFT,Deposit,,,,CAD,70,,,70\n")


def _ws_item(sid, *, ref, name=None, account_id=None, replace=False):
    return {"ref": ref, "name": name, "account_id": account_id, "replace": replace,
            "rows": [{"symbol_id": sid, "shares": 10, "avg_cost": "10"}],
            "cash": {"CAD": "400", "USD": "0"}}


def test_wealthsimple_all_accounts_create_then_replace_linked(client):
    sid = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 10)])
        s.commit()
    p = client.post("/api/import/wealthsimple/preview", json={"csv": _ws_file()}).json()["accounts"]
    assert [(a["label"], a["default_name"], a["linked"]) for a in p] == [
        ("Non-registered (…N1)", "Wealthsimple Non-registered", None),
        ("TFSA (…T1)", "Wealthsimple TFSA", None)]
    tfsa = p[1]
    assert tfsa["ref"] == "wealthsimple:T1" and tfsa["cash"]["CAD"] == "400.00"
    assert tfsa["preview"][0]["symbol_id"] == sid

    body = {"items": [_ws_item(sid, ref="wealthsimple:T1", name="Wealthsimple TFSA"),
                      {**_ws_item(sid, ref="wealthsimple:N1", name="Wealthsimple Non-registered"),
                       "rows": [], "cash": {"CAD": "70", "USD": "0"}}]}
    done = client.post("/api/import/wealthsimple", json=body).json()["imported"]
    assert [d["name"] for d in done] == ["Wealthsimple TFSA", "Wealthsimple Non-registered"]
    tfsa_id = done[0]["account_id"]
    assert client.get(f"/api/accounts/{tfsa_id}/settings").json()["platform"] == "Wealthsimple"
    d = client.get(f"/api/accounts/{tfsa_id}/dashboard").json()
    assert d["account"]["cad_cash"] == "400.00" and d["positions"][0]["shares"] == "10"

    # A second import of the same file finds the linked accounts ...
    p = client.post("/api/import/wealthsimple/preview", json={"csv": _ws_file()}).json()["accounts"]
    assert p[1]["linked"] == {"id": tfsa_id, "name": "Wealthsimple TFSA", "empty": False}
    assert p[1]["default_name"] == "Wealthsimple TFSA"
    # ... refuses to make a duplicate, and asks before replacing.
    r = client.post("/api/import/wealthsimple", json={"items": [
        _ws_item(sid, ref="wealthsimple:T1", name="Copy")]})
    assert r.status_code == 409 and "already imported into Wealthsimple TFSA" in r.json()["detail"]
    r = client.post("/api/import/wealthsimple", json={"items": [
        _ws_item(sid, ref="wealthsimple:T1", account_id=tfsa_id)]})
    assert r.status_code == 409 and r.json()["detail"] == "confirm replacing: Wealthsimple TFSA"
    r = client.post("/api/import/wealthsimple", json={"items": [
        {**_ws_item(sid, ref="wealthsimple:T1", account_id=tfsa_id, replace=True),
         "cash": {"CAD": "1", "USD": "0"}}]})
    assert r.status_code == 200
    assert client.get(f"/api/accounts/{tfsa_id}/dashboard").json()["account"]["cad_cash"] == "1.00"


def test_wealthsimple_all_accounts_is_all_or_nothing(client):
    sid = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 10)])
        s.commit()
    before = len(client.get("/api/accounts").json())
    r = client.post("/api/import/wealthsimple", json={"items": [
        _ws_item(sid, ref="wealthsimple:T1", name="Fine"),
        _ws_item(sid, ref="wealthsimple:N1", name="Paper account")]})  # name taken
    assert r.status_code == 422 and "already exists" in r.json()["detail"]
    assert len(client.get("/api/accounts").json()) == before
    bad = {"items": [_ws_item(sid, ref="wealthsimple:T1", name="A"), _ws_item(sid, ref="wealthsimple:T1", name="B")]}
    assert client.post("/api/import/wealthsimple", json=bad).status_code == 422
    assert client.post("/api/import/wealthsimple", json={"items": [
        _ws_item(sid, ref="ibkr:X", name="A")]}).status_code == 422


def test_single_account_import_records_the_link(client):
    sid = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 10)])
        s.commit()
    acc = client.post("/api/accounts", json={"name": "Mine"}).json()["id"]
    body = {**_holdings_body(sid), "external_ref": "wealthsimple:T1"}
    assert client.post(f"/api/accounts/{acc}/import", json=body).status_code == 200
    p = client.post("/api/import/wealthsimple/preview", json={"csv": _ws_file()}).json()["accounts"]
    assert p[1]["linked"]["id"] == acc


def test_orders_accept_fractional_shares_to_four_places(client):
    sym_id = new_symbol_id(client)
    with db(client) as s:
        load_bars(s, s.get(Symbol, sym_id), [bar(FRI, 50)])
        s.commit()
    base = {"side": "BUY", "symbol_id": sym_id, "order_type": "MARKET", "tif": "DAY"}
    p = client.post(f"{A}/orders/preview", json={**base, "shares": "0.5"}).json()
    assert p["est_cost"] == "25.00"
    r = client.post(f"{A}/orders", json={**base, "shares": "2.1234"})
    assert r.status_code == 201 and r.json()["shares"] == "2.1234"
    for bad in ("0", "-1", "1.23456", "abc"):
        assert client.post(f"{A}/orders", json={**base, "shares": bad}).status_code == 422, bad


def test_delete_account_removes_its_ledger_only(client):
    from invstr.models import (
        Account,
        AccountFlow,
        AccountSnapshot,
        AccountStrategy,
        Order,
        SignalAction,
    )
    two = new_account(client)
    with db(client) as s:
        sym = Symbol(ticker="DEL", currency="CAD", exchange="", name="DEL")
        s.add(sym)
        s.flush()
        st = s.scalar(select(Strategy))
        mine = hold(s, sym, 10, "40", strategy_id=st.id, account_id=two)
        theirs = hold(s, sym, 5, "40", strategy_id=st.id, account_id=1)
        s.add(Trade(position_id=mine.id, side="BUY", shares=Decimal(10), price=Decimal(40),
                    currency="CAD", fill_date=FRI, reason="MANUAL"))
        sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="SELL",
                     close=Decimal(50), rank_score=1.0, position_id=mine.id)
        keep = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="SELL",
                      close=Decimal(50), rank_score=1.0, position_id=theirs.id)
        s.add_all([sig, keep])
        s.flush()
        s.add(SignalAction(signal_id=sig.id, account_id=two, status="SKIPPED"))
        s.add(Order(account_id=two, symbol_id=sym.id, side="SELL", shares=Decimal(10),
                    position_id=mine.id, signal_id=sig.id, fill_on=MON))
        s.add(AccountSnapshot(account_id=two, date=FRI, total_cad=Decimal(1),
                              net_deposits_cad=Decimal(1), usd_cad=Decimal(1)))
        s.add(AccountFlow(account_id=two, date=FRI, amount_cad=Decimal(1), kind="IMPORT"))
        s.commit()
        keep_id = keep.id

    assert client.delete(f"/api/accounts/{two}").status_code == 204
    assert client.get(f"/api/accounts/{two}/settings").status_code == 404
    with db(client) as s:
        for model in (CashEntry, Position, Order, SignalAction, AccountSnapshot, AccountFlow,
                      AccountStrategy):
            assert s.scalars(select(model).where(model.account_id == two)).all() == []
        assert s.scalars(select(Trade)).all() == []
        assert [x.id for x in s.scalars(select(Signal))] == [keep_id]
        assert s.get(Account, 1) is not None
        assert len(s.scalars(select(Position).where(Position.account_id == 1)).all()) == 1


def test_delete_last_account_is_refused(client):
    r = client.delete(A)
    assert r.status_code == 409
    assert "only account" in r.json()["detail"]
    assert client.delete("/api/accounts/99").status_code == 404


def test_adding_a_stock_signals_on_the_latest_close(tmp_path):
    bars = make_bars(date(2026, 10, 1), [100.0 - i for i in range(37)])  # RSI far below 30
    assert bars[-1].date == FRI
    src = FakeSource("fake", bars={"DROP": bars})
    with make_client(tmp_path, sources=[src]) as c:
        with db(c) as s:  # Friday's run happened before the stock was on a watchlist
            s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22),
                      finished_at=datetime(2026, 11, 20, 22), status="OK"))
            s.commit()
        assert c.get(f"{A}/dashboard").json()["buy_signals"] == []
        wl = c.get("/api/watchlists").json()[0]["id"]
        r = c.post(f"/api/watchlists/{wl}/items", json={"ticker": "DROP", "currency": "CAD"})
        assert r.status_code == 201, r.text
        c.app.state.backfill_thread.join(5)
        [sig] = c.get(f"{A}/dashboard").json()["buy_signals"]
        assert (sig["ticker"], sig["run_date"]) == ("DROP", "2026-11-20")
        # Adding it again does nothing new.
        c.post(f"/api/watchlists/{wl}/items", json={"ticker": "DROP", "currency": "CAD"})
        assert len(c.get(f"{A}/dashboard").json()["buy_signals"]) == 1


def test_preview_default_stop_pct_strategy_vs_account(client):
    sid = new_signal(client)
    sym_id = priced(client, sid)
    with db(client) as s:
        st = s.scalar(select(Strategy))
        st.definition = {**st.definition, "stop_pct": 5}
        s.commit()
    body = {"side": "BUY", "symbol_id": sym_id, "shares": 1}
    plain = client.post(f"{A}/orders/preview", json=body).json()
    assert plain["default_stop_pct"] == "10"
    assert plain["suggested_shares"] == "200"
    sig = client.post(f"{A}/orders/preview", json={**body, "signal_id": sid}).json()
    assert sig["default_stop_pct"] == "5"
    assert sig["stop_price"] == "47.5000"


def _plan_step(client, sym_id, *, max_value=None, trigger=None):
    from invstr.paper import plans
    with db(client) as s:
        plan = plans.create_plan(s, account_id=1, symbol_id=sym_id, today=FRI)
        plans.save_plan(s, plan.id, plans.PlanBody.model_validate({
            "max_value_cad": max_value,
            "steps": [{"amount_kind": "SHARES", "amount": "5",
                       "trigger": trigger or {"kind": "EVENT", "text": "go"}}]}), today=FRI)
        st = s.scalar(select(PlanStep))
        s.commit()
        return plan.id, st.id


def test_order_with_plan_step_marks_it_ordered(client):
    sym_id = priced(client, new_signal(client))
    plan_id, step_id = _plan_step(client, sym_id)
    body = {"side": "BUY", "symbol_id": sym_id, "shares": 5, "plan_step_id": step_id}
    r = client.post(f"{A}/orders", json=body)
    assert r.status_code == 422 and "not ready" in r.text  # still WAITING
    with db(client) as s:
        from invstr.paper import plans
        plans.tick_event(s, plan_id, step_id, today=FRI)
        s.commit()
    r = client.post(f"{A}/orders", json={**body, "symbol_id": sym_id + 99})
    assert r.status_code == 422
    r = client.post(f"{A}/orders", json=body)
    assert r.status_code == 201, r.text
    with db(client) as s:
        st = s.get(PlanStep, step_id)
        assert st.status == "ORDERED" and st.order_id == r.json()["id"]
    assert client.post(f"{A}/orders", json=body).status_code == 422  # not twice


def test_order_with_plan_step_wrong_account_or_sell_is_422(client):
    sym_id = priced(client, new_signal(client))
    _, step_id = _plan_step(client, sym_id)
    r = client.post(f"{A}/orders", json={"side": "SELL", "symbol_id": sym_id, "shares": 1,
                                         "position_id": 1, "plan_step_id": step_id})
    assert r.status_code == 422


def test_preview_warns_over_plan_cap(client):
    sym_id = priced(client, new_signal(client), close=50.0)
    _plan_step(client, sym_id, max_value="400")
    body = {"side": "BUY", "symbol_id": sym_id, "shares": 10}  # C$500 > room 400
    w = client.post(f"{A}/orders/preview", json=body).json()["warnings"]
    assert "over your plan cap (room C$400.00)" in w
    w = client.post(f"{A}/orders/preview", json={**body, "shares": 8}).json()["warnings"]
    assert not any("plan cap" in x for x in w)


def test_wealthsimple_import_into_day_account_refused(client):
    from invstr.accounts import create_account
    from invstr.models import CashEntry, Position
    with db(client) as s:
        sym = Symbol(ticker="WSD", currency="CAD", exchange="", name="WSD")
        s.add(sym)
        day = create_account(s, "Day", kind="DAY")
        s.commit()
        day_id, sym_id = day.id, sym.id
    body = {"items": [{"ref": "wealthsimple:H1", "account_id": day_id, "replace": True,
                       "rows": [{"symbol_id": sym_id, "shares": "5", "avg_cost": "10"}],
                       "cash": {"CAD": "100"}}]}
    r = client.post(f"{A}/import/wealthsimple", json=body)
    assert r.status_code == 422
    with db(client) as s:
        assert s.get(Account, day_id).external_ref is None
        assert s.scalars(select(Position).where(Position.account_id == day_id)).all() == []
        assert s.scalars(select(CashEntry).where(CashEntry.account_id == day_id)).all() == []


def test_strategies_list_excludes_day_strategies_and_rows_carry_kind(client):
    rows = client.get("/api/strategies").json()
    assert rows and all(r["kind"] == "INVESTING" for r in rows)
    assert "ORB + VWAP" not in [r["name"] for r in rows]


def test_watchlist_stocks(client):
    wl = client.post("/api/watchlists", json={"name": "Tech"}).json()["id"]
    sig_id = new_signal(client, "AAA")  # a NEW BUY signal on FRI, held below
    with db(client) as s:
        aaa = s.get(Signal, sig_id).symbol_id
        bbb = Symbol(ticker="BBB", currency="CAD", exchange="TSX", name="BBB")
        s.add(bbb)
        s.flush()
        load_bars(s, s.get(Symbol, aaa), [bar(FRI, 50)])
        hold(s, s.get(Symbol, aaa), 5, "40")
        replay = Account(name="Hidden", kind="REPLAY", watchlists_all=True)
        s.add(replay)
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="OK"))
        st = s.scalar(select(Strategy))
        rep = DayReplay(strategy_id=st.id, account_id=replay.id, days=1, start=FRI, end=FRI)
        s.add(rep)
        s.flush()
        # a replay's signal and a held position of the replay account are not live data
        s.add(Signal(run_date=FRI, strategy_id=st.id, symbol_id=bbb.id, side="BUY",
                     close=Decimal(5), rank_score=1.0, status="NEW", replay_id=rep.id))
        s.flush()
        hold(s, bbb, 1, "5", account_id=replay.id)
        s.commit()
        bbb_id = bbb.id
    for sid in (aaa, bbb_id):
        r = client.post(f"/api/watchlists/{wl}/items",
                        json={"ticker": "AAA" if sid == aaa else "BBB", "currency": "CAD",
                              "exchange": ""})
        assert r.status_code == 201, r.text
    got = client.get(f"/api/watchlists/{wl}/stocks")
    assert got.status_code == 200
    body = got.json()
    assert body["id"] == wl and body["name"] == "Tech"
    acc1 = client.get("/api/accounts").json()[0]["name"]
    assert body["used_by"] == [acc1]
    a, b = body["stocks"]
    assert (a["ticker"], b["ticker"]) == ("AAA", "BBB")
    assert a["symbol_id"] == aaa and a["currency"] == "CAD"
    assert a["price"] is not None
    assert (a["buy_signals"], a["held_in"]) == (1, [acc1])
    assert b["price"] is None and b["change_pct"] is None
    assert (b["buy_signals"], b["held_in"]) == (0, [])
    assert client.get("/api/watchlists/999/stocks").status_code == 404


def test_watchlist_stocks_without_any_run_has_no_buy_signals(client):
    wl = client.post("/api/watchlists", json={"name": "Fresh"}).json()["id"]
    sig_id = new_signal(client, "AAA")  # a NEW BUY signal exists, but no OK run does
    with db(client) as s:
        assert s.scalar(select(Run).where(Run.status == "OK")) is None
        assert s.get(Signal, sig_id) is not None
    for t in ("AAA", "BBB"):
        assert client.post(f"/api/watchlists/{wl}/items",
                           json={"ticker": t, "currency": "CAD", "exchange": ""}).status_code == 201
    got = client.get(f"/api/watchlists/{wl}/stocks")
    assert got.status_code == 200
    assert [x["buy_signals"] for x in got.json()["stocks"]] == [0, 0]


def test_account_positions_endpoint(client):
    j = client.get(f"{A}/positions", params={"range": "ALL"}).json()
    assert j["kind"] == "INVESTING" and j["end"] == "2026-11-21" and isinstance(j["positions"], list)
    today = client.get(f"{A}/positions", params={"range": "TODAY"}).json()
    assert today["start"] == today["end"] == "2026-11-21"
    assert client.get(f"{A}/positions", params={"range": "5Y"}).status_code == 422


def test_import_api_409_with_shorts(client):
    from tests.paper.helpers import short

    sid = new_symbol_id(client)
    acc = client.post("/api/accounts", json={"name": "Shorty"}).json()["id"]
    with db(client) as s:
        load_bars(s, s.get(Symbol, sid), [bar(FRI, 10)])
        short(s, s.get(Symbol, sid), "10", "10", "100", account_id=acc)
        s.commit()
    r = client.post(f"/api/accounts/{acc}/import", json=_holdings_body(sid, replace=True))
    assert r.status_code == 409 and "Cover your shorts first" in r.json()["detail"]
    body = {"items": [_ws_item(sid, ref="wealthsimple:S1", account_id=acc, replace=True)]}
    r = client.post("/api/import/wealthsimple", json=body)
    assert r.status_code == 409 and "Cover your shorts first" in r.json()["detail"]
    with db(client) as s:
        assert s.get(Account, acc).external_ref is None
