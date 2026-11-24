from copy import deepcopy
from decimal import Decimal

from sqlalchemy import select

from invstr.accounts import account_strategy_ids
from invstr.app_settings import get_app_settings
from invstr.models import Account, AccountSnapshot, CashEntry, Position, Strategy, Trade
from invstr.strategy.rules import SEED_RSI_DEF
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import FRI, MON, hold, symbol


def body(name="S1"):
    return {"name": name, "definition": deepcopy(SEED_RSI_DEF)}


def test_list_has_superset_fields(client):  # noqa: F811
    row = client.get("/api/strategies").json()[0]
    assert {"id", "name", "definition", "active", "archived", "locked",
            "accounts", "stats", "open_value_cad"} <= set(row)
    assert "watchlist_ids" not in row  # accounts choose their stocks
    assert row["stats"]["closed"] == 0 and row["open_value_cad"] == "0.00"
    assert client.get("/api/strategies?archived=true").json() == []


def test_crud_and_errors(client):  # noqa: F811
    r = client.post("/api/strategies", json=body())
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.post("/api/strategies", json=body()).status_code == 422  # duplicate name
    r = client.put(f"/api/strategies/{sid}", json={"name": "S2", "active": False})
    assert r.status_code == 200 and r.json()["name"] == "S2" and r.json()["active"] is False
    assert client.put(f"/api/strategies/{sid}", json={"name": ""}).status_code == 422
    assert client.put("/api/strategies/999", json={"name": "x"}).status_code == 404
    r = client.post(f"/api/strategies/{sid}/duplicate")
    assert r.status_code == 201 and r.json()["name"] == "S2 (copy)"
    assert client.post(f"/api/strategies/{sid}/archive").json()["archived"] is True
    assert [x["id"] for x in client.get("/api/strategies?archived=true").json()] == [sid]
    assert client.post(f"/api/strategies/{sid}/restore").json()["archived"] is False
    assert client.delete(f"/api/strategies/{sid}").status_code == 204
    assert client.delete(f"/api/strategies/{sid}").status_code == 404
    assert client.post("/api/strategies/999/archive").status_code == 404
    assert client.post("/api/strategies/999/duplicate").status_code == 404


def test_strategies_have_no_watchlists(client):  # noqa: F811
    r = client.post("/api/strategies", json={**body(), "watchlist_ids": []})
    assert r.status_code == 422 and "watchlist_ids" in r.text
    sid = client.post("/api/strategies", json=body()).json()["id"]
    assert client.put(f"/api/strategies/{sid}", json={"watchlist_ids": [1]}).status_code == 422


def test_rows_show_each_accounts_stocks(client):  # noqa: F811
    with db(client) as s:
        a, b, c = symbol(s, "AAA"), symbol(s, "BBB"), symbol(s, "CCC")
        s.commit()
        ids = (a.ticker, b.ticker, c.ticker)
    one = client.post("/api/watchlists", json={"name": "One"}).json()["id"]
    two = client.post("/api/watchlists", json={"name": "Two"}).json()["id"]
    for wl, tickers in ((one, ids[:2]), (two, ids[1:])):
        for t in tickers:
            client.post(f"/api/watchlists/{wl}/items", json={"ticker": t, "currency": "CAD"})
    client.patch("/api/accounts/1", json={"watchlists_all": False, "watchlist_ids": [one, two],
                                          "scan_on": True, "scan_top_n": 5})
    [acc] = client.get("/api/strategies").json()[0]["accounts"]
    assert acc == {"id": 1, "name": acc["name"], "stocks": 3, "scan_on": True, "scan_top_n": 5}


def test_locked_and_in_use(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "AAA")
        hold(s, sym, 5, "10", strategy_id=1)
        s.commit()
    assert client.get("/api/strategies").json()[0]["locked"] is True
    new_def = deepcopy(SEED_RSI_DEF)
    new_def["stop_pct"] = "7"
    assert client.put("/api/strategies/1", json={"definition": new_def}).status_code == 409
    assert client.delete("/api/strategies/1").status_code == 409


def deposit(s, account_id):
    return s.scalar(select(CashEntry.amount).where(
        CashEntry.account_id == account_id, CashEntry.kind == "DEPOSIT"))


def test_open_value_null_without_fx_rate(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "USDX", "USD")
        hold(s, sym, 5, "10", strategy_id=1)
        s.commit()
    row = client.get("/api/strategies").json()[0]
    assert row["open_value_cad"] is None


def test_test_endpoint(client):  # noqa: F811
    sid = client.post("/api/strategies", json=body("Mine")).json()["id"]
    r = client.post(f"/api/strategies/{sid}/test", json={})
    assert r.status_code == 201 and r.json()["name"] == "Mine"
    assert client.post(f"/api/strategies/{sid}/test").json()["name"] == "Mine 2"
    aid = r.json()["account_id"]
    with db(client) as s:
        acc = s.get(Account, aid)
        assert acc.auto_trade and acc.platform == "Paper test"
        assert account_strategy_ids(s, aid) == {sid}
        assert deposit(s, aid) == get_app_settings(s).starting_cash_cad
    row = next(x for x in client.get("/api/strategies").json() if x["id"] == sid)
    assert next(a["id"] for a in row["accounts"]) == aid
    r = client.post(f"/api/strategies/{sid}/test", json={"name": "X", "starting_cash_cad": "500"})
    assert r.json()["name"] == "X"
    with db(client) as s:
        assert deposit(s, r.json()["account_id"]) == Decimal("500.00")
    client.post(f"/api/strategies/{sid}/archive")
    assert client.post(f"/api/strategies/{sid}/test").status_code == 409
    assert client.post("/api/strategies/999/test").status_code == 404


def test_compare(client):  # noqa: F811
    sid = client.post("/api/strategies", json=body("Mine")).json()["id"]
    aid = client.post(f"/api/strategies/{sid}/test", json={}).json()["account_id"]
    rows = client.get("/api/compare").json()
    assert [r["account_id"] for r in rows] == [aid]
    r = rows[0]
    assert r["strategies"] == ["Mine"] and r["auto_trade"] is True
    assert r["series"] == [] and r["return_pct"] is None and r["invested_pct"] is None
    assert r["stats"]["closed"] == 0
    all_rows = client.get("/api/compare?include_all=true").json()
    assert len(all_rows) == 2


def test_compare_with_snapshots_and_stats(client):  # noqa: F811
    sid = client.post("/api/strategies", json=body("Mine")).json()["id"]
    aid = client.post(f"/api/strategies/{sid}/test", json={}).json()["account_id"]
    with db(client) as s:
        sym = symbol(s, "AAA")
        pos = hold(s, sym, 10, "10", strategy_id=sid, account_id=aid)
        s.add(Trade(position_id=pos.id, side="SELL", shares=Decimal(10), price=Decimal(11),
                    currency="CAD", fill_date=MON, reason="SIGNAL", avg_cost=Decimal(10),
                    realized_pnl=Decimal(10), fx_rate=Decimal(1)))
        for d, tot in ((FRI, "1000"), (MON, "1100")):
            s.add(AccountSnapshot(account_id=aid, date=d, total_cad=Decimal(tot),
                                  net_deposits_cad=Decimal(1000), usd_cad=Decimal("1.4"),
                                  stale_fx=False))
        s.commit()
    r = client.get("/api/compare").json()[0]
    assert [p["return_pct"] for p in r["series"]] == ["0.00", "10.00"]
    assert r["return_pct"] == "10.00" and r["max_drawdown_pct"] == "0.00"
    assert r["stats"]["closed"] == 1 and r["stats"]["win_rate"] == "100.00"
    assert r["invested_pct"] is not None
    st = next(x for x in client.get("/api/strategies").json() if x["id"] == sid)
    assert st["stats"]["realized_cad"] == "10.00"
    assert st["open_value_cad"] == "100.00"  # one OPEN position of 10 shares at avg cost 10
    with db(client) as s:
        assert s.scalar(select(Position.id).where(Position.strategy_id == sid)) is not None
        assert s.get(Strategy, sid) is not None


def test_test_endpoint_refuses_paused(client):  # noqa: F811
    sid = client.post("/api/strategies", json=body("Mine")).json()["id"]
    client.put(f"/api/strategies/{sid}", json={"active": False})
    r = client.post(f"/api/strategies/{sid}/test")
    assert r.status_code == 409 and "resume it first" in r.json()["detail"]


def test_delete_watchlist_removes_it_from_accounts(client):  # noqa: F811
    a = client.post("/api/watchlists", json={"name": "A"}).json()["id"]
    b = client.post("/api/watchlists", json={"name": "B"}).json()["id"]
    client.patch("/api/accounts/1", json={"watchlists_all": False, "watchlist_ids": [a, b]})
    assert client.delete(f"/api/watchlists/{b}").status_code == 204
    assert client.get("/api/accounts/1/settings").json()["watchlist_ids"] == [a]
