"""Replays HTTP API (both kinds): start, list, stop, delete, day and month drill-downs."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from invstr.api import routes_replays
from invstr.models import (
    Account,
    AccountSnapshot,
    DayReplay,
    FxRate,
    Position,
    Strategy,
    Trade,
    Watchlist,
)
from tests.api.test_api import db, make_client
from tests.api.test_day_api import MON_10, day_strategy_id, stock
from tests.day.test_orders import utc


@pytest.fixture
def client(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(routes_replays, "launch_replay", lambda state, replay_id: launched.append(replay_id))
    with make_client(tmp_path, now=MON_10) as c:
        c.launched = launched
        with db(c) as s:
            s.add(FxRate(date=date(2026, 11, 20), usd_cad=Decimal("1.40"), source="t"))
            s.commit()
        yield c


def invest_strategy_id(client) -> int:
    with db(client) as s:
        return s.scalar(select(Strategy.id).where(Strategy.kind == "INVESTING").order_by(Strategy.id))


# --- replays ------------------------------------------------------------------------------


def test_replay_start_409_detail_delete(client):
    sid = day_strategy_id(client)
    r = client.post("/api/replays", json={"strategy_id": sid, "days": 3})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "QUEUED" and rep["days_requested"] == 3 and rep["strategy"]
    assert client.launched == [rep["id"]]  # started once, after the commit
    again = client.post("/api/replays", json={"strategy_id": sid, "days": 3})
    assert again.status_code == 409 and client.launched == [rep["id"]]
    assert client.get(f"/api/replays/{rep['id']}").json()["status"] == "QUEUED"
    assert [x["id"] for x in client.get("/api/replays").json()] == [rep["id"]]
    assert client.delete(f"/api/replays/{rep['id']}").status_code == 409  # running
    assert client.get("/api/replays/999").status_code == 404
    assert client.get("/api/replays/999/days/2026-11-20").status_code == 404
    assert client.delete("/api/replays/999").status_code == 404
    with db(client) as d:
        row = d.get(DayReplay, rep["id"])
        row.status = "DONE"
        acc_id = row.account_id
        d.commit()
    assert client.delete(f"/api/replays/{rep['id']}").status_code == 204
    with db(client) as d:
        assert d.get(DayReplay, rep["id"]) is None and d.get(Account, acc_id) is None


def test_stop_a_running_replay(client):
    r = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    rid = r.json()["id"]
    stopped = client.post(f"/api/replays/{rid}/stop")
    assert stopped.status_code == 200 and stopped.json()["stop_requested"] is True
    with db(client) as d:
        d.get(DayReplay, rid).status = "STOPPED"
        d.commit()
    assert client.post(f"/api/replays/{rid}/stop").status_code == 409
    assert client.post("/api/replays/999/stop").status_code == 404


def test_replay_validation(client):
    sid = day_strategy_id(client)
    assert client.post("/api/replays", json={"strategy_id": sid, "days": 0}).status_code == 422
    day = client.post("/api/accounts", json={"name": "Day", "kind": "DAY", "starting_cash_cad": "25000"}).json()["id"]
    assert client.post("/api/replays", json={"strategy_id": invest_strategy_id(client), "account_id": day}
                       ).status_code == 422  # settings come from an investing account
    assert client.post("/api/replays", json={"strategy_id": 999}).status_code == 404
    assert client.post("/api/replays", json={"strategy_id": sid, "account_id": 1}
                       ).status_code == 422  # settings come from a day account
    src = client.get("/api/strategies?kind=DAY").json()[0]
    us = client.post("/api/strategies", json={"name": "US only", "kind": "DAY", "definition": {
        **src["definition"], "markets": ["US"]}}).json()["id"]
    r = client.post("/api/replays", json={"strategy_id": us, "watchlists_all": False,
                                          "scan_on": True, "scan_markets": ["CA"]})
    assert r.status_code == 422 and "no stocks to buy" in r.json()["detail"]
    assert client.launched == []


def test_replay_uses_the_apps_sources_for_the_cut(client):
    class Short:
        name = "yahoo"

        def max_history_days(self, minutes):
            return 2

    client.app.state.replay_sources = [Short()]
    r = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 5})
    assert r.status_code == 201 and "2 of 5" in r.json()["source_note"]


def test_replay_day_drill_down_trades_carry_filled_at_and_reason(client):
    sym = stock(client)
    r = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    rid = r.json()["id"]
    with db(client) as d:
        rep = d.get(DayReplay, rid)
        pos = Position(account_id=rep.account_id, symbol_id=sym, shares=Decimal(1),
                       avg_cost=Decimal(100), opened_on=rep.start, status="CLOSED")
        d.add(pos)
        d.flush()
        d.add(Trade(position_id=pos.id, side="SELL", shares=Decimal(1), price=Decimal(101), currency="CAD",
                    fx_rate=Decimal(1), fill_date=rep.start, filled_at=utc("10:00", rep.start),
                    reason="TARGET", avg_cost=Decimal(100), realized_pnl=Decimal(1),
                    commission=Decimal(0)))
        day = rep.start
        d.commit()
    rows = client.get(f"/api/replays/{rid}/days/{day.isoformat()}").json()
    assert len(rows) == 1 and rows[0]["reason"] == "TARGET"
    assert rows[0]["filled_at"] == utc("10:00", day).isoformat()




def test_replay_thread_failure_marks_the_replay_failed(client, monkeypatch):
    monkeypatch.undo()  # the real launch_replay, with run_replay failing before its own try
    def boom(*a, **k):
        raise RuntimeError("no luck")
    monkeypatch.setattr(routes_replays, "run_replay", boom)
    r = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    assert r.status_code == 201
    import time
    for _ in range(100):
        got = client.get(f"/api/replays/{r.json()['id']}").json()
        if got["status"] == "FAILED":
            break
        time.sleep(0.05)
    assert got["status"] == "FAILED" and got["message"] == "no luck"

# --- investment replays and the new paths ---------------------------------------------------


def test_start_an_investment_replay(client):
    sid = invest_strategy_id(client)
    r = client.post("/api/replays", json={"strategy_id": sid, "months": 3, "stocks": "BROADER",
                                          "cash_cad": "10000", "cash_usd": "5000"})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["kind"] == "INVESTING" and rep["status"] == "QUEUED" and rep["months"] == 3
    assert client.launched == [rep["id"]]
    with db(client) as d:
        row = d.get(DayReplay, rep["id"])
        assert (row.stocks, row.cash_cad, row.cash_usd) == ("BROADER", Decimal(10000), Decimal(5000))
    default = client.post("/api/replays", json={"strategy_id": sid})  # one at a time
    assert default.status_code == 409


def test_investment_replay_defaults_and_validation(client):
    sid = invest_strategy_id(client)
    assert client.post("/api/replays", json={"strategy_id": sid, "months": 0}).status_code == 422
    assert client.post("/api/replays", json={"strategy_id": sid, "months": 37}).status_code == 422
    assert client.post("/api/replays", json={"strategy_id": sid, "stocks": "ALL"}).status_code == 422
    assert client.post("/api/replays", json={"strategy_id": sid, "cash_cad": "-1"}).status_code == 422
    for big in ("1e400", "1000000001"):  # was a 500 (InvalidOperation) for 1e400
        for key in ("cash_cad", "cash_usd"):
            assert client.post("/api/replays", json={"strategy_id": sid, key: big}).status_code == 422
    assert client.launched == []
    r = client.post("/api/replays", json={"strategy_id": sid})
    assert r.status_code == 201 and r.json()["months"] == 6
    with db(client) as d:
        row = d.get(DayReplay, r.json()["id"])
        assert (row.stocks, row.cash_cad, row.cash_usd) == ("STRATEGY", Decimal(25000), Decimal(25000))


def test_start_body_takes_the_stock_choice(client):
    sid = invest_strategy_id(client)
    with db(client) as d:
        wl = Watchlist(name="Picked")
        d.add(wl)
        d.commit()
        wl_id = wl.id
    for bad in ({"scan_top_n": 0}, {"scan_top_n": 51}, {"scan_markets": ["XX"]},
                {"watchlist_ids": [999]}, {"scan_on": True, "scan_markets": []},
                {"watchlists_all": False}, {"broader": "maybe"}, {"scan": True}):
        r = client.post("/api/replays", json={"strategy_id": sid, **bad})
        assert r.status_code == 422, (bad, r.text)
    assert client.launched == []
    r = client.post("/api/replays", json={
        "strategy_id": sid, "watchlists_all": False, "watchlist_ids": [wl_id], "scan_on": True,
        "scan_markets": ["CA", "US"], "scan_top_n": 5, "broader": False})
    assert r.status_code == 201, r.text
    row = r.json()
    assert {k: row[k] for k in ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets",
                                "scan_top_n", "broader", "stocks")} == {
        "watchlists_all": False, "watchlist_ids": [wl_id], "scan_on": True,
        "scan_markets": ["US", "CA"], "scan_top_n": 5, "broader": False, "stocks": "STRATEGY"}
    listed = client.get("/api/replays").json()[0]
    assert (listed["scan_on"], listed["broader"]) == (True, False)


def test_the_old_stocks_field_is_still_mapped(client):
    r = client.post("/api/replays", json={"strategy_id": invest_strategy_id(client),
                                          "stocks": "BROADER"})
    assert r.status_code == 201, r.text
    assert (r.json()["broader"], r.json()["watchlists_all"], r.json()["scan_on"]) == \
        (True, True, False)


def test_list_filters_by_kind(client):
    day = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2}).json()
    with db(client) as d:
        d.get(DayReplay, day["id"]).status = "DONE"
        d.commit()
    inv = client.post("/api/replays", json={"strategy_id": invest_strategy_id(client)}).json()
    ids = lambda q: [x["id"] for x in client.get(f"/api/replays{q}").json()]
    assert ids("") == [inv["id"], day["id"]]  # newest first
    assert ids("?kind=DAY") == [day["id"]]
    assert ids("?kind=INVESTING") == [inv["id"]]
    assert client.get("/api/replays?kind=nope").status_code == 422


def test_month_drill_down_stop_and_delete(client):
    sym = stock(client)
    rid = client.post("/api/replays", json={"strategy_id": invest_strategy_id(client)}).json()["id"]
    assert client.get(f"/api/replays/{rid}/months/2026-11").json() == []
    assert client.get(f"/api/replays/{rid}/months/nope").status_code == 422
    assert client.get("/api/replays/999/months/2026-11").status_code == 404
    with db(client) as d:
        rep = d.get(DayReplay, rid)
        pos = Position(account_id=rep.account_id, symbol_id=sym, shares=Decimal(1),
                       avg_cost=Decimal(100), opened_on=date(2026, 11, 10), status="OPEN")
        d.add(pos)
        d.flush()
        d.add(Trade(position_id=pos.id, side="BUY", shares=Decimal(1), price=Decimal(100),
                    currency="CAD", fx_rate=Decimal(1), fill_date=date(2026, 11, 10),
                    filled_at=utc("10:00", date(2026, 11, 10)), reason="SIGNAL",
                    avg_cost=Decimal(100), commission=Decimal(0)))
        d.commit()
    rows = client.get(f"/api/replays/{rid}/months/2026-11").json()
    assert len(rows) == 1 and rows[0]["side"] == "BUY"
    assert client.get(f"/api/replays/{rid}/months/2026-10").json() == []
    assert client.post(f"/api/replays/{rid}/stop").json()["stop_requested"] is True
    assert client.delete(f"/api/replays/{rid}").status_code == 409
    with db(client) as d:
        row = d.get(DayReplay, rid)
        row.status = "STOPPED"
        acc = row.account_id
        d.commit()
    assert client.delete(f"/api/replays/{rid}").status_code == 204
    with db(client) as d:
        assert d.get(DayReplay, rid) is None and d.get(Account, acc) is None


def test_old_day_replay_paths_are_gone(client):
    r = client.post("/api/day/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    assert r.status_code != 201 and client.launched == []
    got = client.get("/api/day/replays")
    assert not (got.status_code < 300 and got.headers["content-type"].startswith("application/json"))


PAGE_KEYS = {"spark", "end_value_cad", "start_value_cad", "gain_cad", "cash_cad", "cash_usd", "stock_count", "settings",
             "strategy_kind", "rules_changed", "rules"}


def add_snapshots(client, rid, totals):
    with db(client) as d:
        acc = d.get(DayReplay, rid).account_id
        for i, v in enumerate(totals):
            d.add(AccountSnapshot(account_id=acc, date=date(2026, 11, 16) + timedelta(days=i),
                                  total_cad=Decimal(v), net_deposits_cad=Decimal(totals[0]),
                                  usd_cad=Decimal("1.4")))
        d.commit()


def test_list_rows_carry_page_fields(client):
    day = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2}).json()
    with db(client) as d:
        d.get(DayReplay, day["id"]).status = "DONE"
        d.commit()
    inv = client.post("/api/replays", json={"strategy_id": invest_strategy_id(client)}).json()
    with db(client) as d:
        stored = len(d.get(DayReplay, inv["id"]).definition["replay_stock_ids"])
    rows = {x["id"]: x for x in client.get("/api/replays").json()}
    for row in rows.values():
        assert PAGE_KEYS <= row.keys() and "series" not in row
        assert row["spark"] == [] and row["end_value_cad"] is None
        assert row["start_value_cad"] is None and row["gain_cad"] is None
        assert set(row["settings"]) == {"risk_pct", "concentration_pct", "stop_pct",
                                        "commission_per_trade", "fx_fee_kind", "fx_fee_value",
                                        "short_enabled", "short_margin_pct", "borrow_fee_pct",
                                        "short_stop_pct", "max_short_pct"}
    i, dy = rows[inv["id"]], rows[day["id"]]
    assert i["cash_cad"] == "25000.00" and i["stock_count"] == stored
    assert i["strategy_kind"] == "INVESTING" and i["rules_changed"] is False
    assert isinstance(i["rules"], dict) and "replay_stock_ids" not in i["rules"]
    assert dy["cash_cad"] == "25000.00" and dy["cash_usd"] == "25000.00"
    assert dy["stock_count"] is None and dy["rules"] is None and dy["rules_changed"] is None
    assert dy["strategy_kind"] == "DAY"


def test_day_detail_has_series_with_values(client):
    rid = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2}).json()["id"]
    add_snapshots(client, rid, ["50000", "51000", "52500"])
    body = client.get(f"/api/replays/{rid}").json()
    assert [p["value_cad"] for p in body["series"]] == ["50000.00", "51000.00", "52500.00"]
    assert all({"date", "return_pct", "value_cad"} == p.keys() for p in body["series"])
    assert body["end_value_cad"] == "52500.00" and len(body["spark"]) == 3
    row = client.get("/api/replays").json()[0]
    assert "series" not in row and row["end_value_cad"] == "52500.00"


def test_combined_start_value_and_gain_leave_out_deposits(client):
    rid = client.post("/api/replays", json={"strategy_id": day_strategy_id(client), "days": 2}).json()["id"]
    with db(client) as d:
        acc = d.get(DayReplay, rid).account_id
        for i, (total, net) in enumerate([("50000", "50000"), ("51000", "50000"), ("53500", "51000")]):
            d.add(AccountSnapshot(account_id=acc, date=date(2026, 11, 16) + timedelta(days=i),
                                  total_cad=Decimal(total), net_deposits_cad=Decimal(net),
                                  usd_cad=Decimal("1.4")))
        d.commit()
    body = client.get(f"/api/replays/{rid}").json()
    assert body["start_value_cad"] == "50000.00" and body["gain_cad"] == "2500.00"


def test_rules_changed_after_edit(client):
    sid = invest_strategy_id(client)
    rid = client.post("/api/replays", json={"strategy_id": sid}).json()["id"]
    assert client.get(f"/api/replays/{rid}").json()["rules_changed"] is False
    with db(client) as d:
        st = d.get(Strategy, sid)
        st.definition = {**st.definition, "stop_pct": 99}
        d.commit()
    assert client.get(f"/api/replays/{rid}").json()["rules_changed"] is True
    with db(client) as d:  # the app deletes a strategy's replays with it; an orphan is defensive
        d.execute(text("PRAGMA foreign_keys=OFF"))
        d.execute(text("DELETE FROM strategies WHERE id = :i"), {"i": sid})
        d.commit()
    body = client.get(f"/api/replays/{rid}").json()
    assert body["rules_changed"] is None and body["strategy"] is None


def test_positions_route(client):
    sid = day_strategy_id(client)
    rid = client.post("/api/replays", json={"strategy_id": sid, "days": 3}).json()["id"]
    r = client.get(f"/api/replays/{rid}/positions")
    assert r.status_code == 200 and r.json() == []
    assert client.get("/api/replays/999/positions").status_code == 404
