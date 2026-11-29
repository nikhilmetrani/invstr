from datetime import date
from decimal import Decimal

import pytest

from invstr.day.limits import LossUnknown
from invstr.paper.valuation import snapshot
from tests.api.test_api import db, make_client
from tests.paper.helpers import FRI, MON, bar, fx_for, hold, load_bars, short, symbol


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def _day(client):
    r = client.post("/api/accounts", json={"name": "Day", "kind": "DAY", "starting_cash_cad": "25000"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_overview_lists_both_kinds_with_a_total_and_group_subtotals(client):
    _day(client)
    body = client.get("/api/overview").json()
    rows = body["accounts"]
    assert [r["kind"] for r in rows] == ["INVESTING", "DAY"]
    assert Decimal(body["total"]["total_cad"]) == sum(Decimal(r["total_cad"]) for r in rows)
    day = rows[1]
    assert day["day"]["open_limit"] == 5 and day["investing"] is None
    assert rows[0]["investing"]["holdings"] == 0 and rows[0]["day"] is None
    assert set(body["groups"]) == {"INVESTING", "DAY"}
    assert body["groups"]["DAY"]["count"] == 1 and body["groups"]["INVESTING"]["count"] == 1
    assert body["groups"]["DAY"]["total_cad"] == day["total_cad"]


def test_overview_new_account_has_empty_spark_and_zero_today(client):
    row = client.get("/api/overview").json()["accounts"][0]
    assert row["spark"] == [] and row["today_change_cad"] == "0.00"
    assert row["plan_items"] == 0


def test_overview_day_loss_unknown_is_not_an_error(client, monkeypatch):
    _day(client)

    def boom(*a, **k):
        raise LossUnknown

    monkeypatch.setattr("invstr.services.overview.daily_loss", boom)
    r = client.get("/api/overview")
    assert r.status_code == 200
    d = r.json()["accounts"][1]["day"]
    assert d["loss_hit"] is False and d["loss_limit"] is None and d["loss_used"] is None


def _second_account(client):
    r = client.post("/api/accounts", json={"name": "Two", "starting_cash_cad": "1000"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_holdings_merge_by_stock_across_accounts(client):
    b = _second_account(client)
    with db(client) as s:
        sym = symbol(s, "AAA")
        load_bars(s, sym, [bar(date(2026, 11, 19), 50, close=50), bar(FRI, 60, close=60)])
        hold(s, sym, 10, "50")
        hold(s, sym, 5, "50", account_id=b)
        s.commit()
    body = client.get("/api/overview").json()
    assert len(body["holdings"]) == 1
    h = body["holdings"][0]
    assert h["shares"] == "15" and [a["id"] for a in h["accounts"]] == [1, b]
    assert h["value_cad"] == "900.00" and h["day_change_pct"] == "20.00"
    assert h["pct_of_total"] is not None


def test_long_and_short_of_one_stock_are_two_rows(client):
    b = _second_account(client)
    with db(client) as s:
        sym = symbol(s, "AAA")
        load_bars(s, sym, [bar(date(2026, 11, 19), 50, close=50), bar(FRI, 60, close=60)])
        hold(s, sym, 100, "50")
        short(s, sym, "40", "55", "1100", account_id=b)
        s.commit()
    hs = client.get("/api/overview").json()["holdings"]
    assert [(h["direction"], h["shares"], h["value_cad"], [a["id"] for a in h["accounts"]])
            for h in hs] == [("LONG", "100", "6000.00", [1]), ("SHORT", "40", "-2400.00", [b])]
    assert Decimal(hs[0]["pct_of_total"]) > 0 > Decimal(hs[1]["pct_of_total"])


def test_holding_without_fx_rate_has_no_value_and_sorts_last(client):
    with db(client) as s:
        cad = symbol(s, "AAA")
        usd = symbol(s, "BBB", "USD")
        load_bars(s, cad, [bar(FRI, 10, close=10)])
        load_bars(s, usd, [bar(FRI, 500, close=500)])
        hold(s, cad, 1, "10")
        hold(s, usd, 100, "500")
        # no FxRate row: a stored snapshot for today is what lets the account be valued
        snapshot(s, date(2026, 11, 21), fx_for(date(2026, 11, 21)), account_id=1)
        s.commit()
    hs = client.get("/api/overview").json()["holdings"]
    assert [h["ticker"] for h in hs] == ["AAA", "BBB"]
    assert hs[1]["value_cad"] is None and hs[1]["pct_of_total"] is None


def test_combined_history_carries_accounts_forward(client):
    b = _day(client)
    d1, d2, d3 = FRI, MON, date(2026, 11, 24)
    with db(client) as s:
        snapshot(s, d1, fx_for(d1), account_id=1)
        snapshot(s, d2, fx_for(d2), account_id=b)
        snapshot(s, d3, fx_for(d3), account_id=1)
        s.commit()
    rows = client.get("/api/overview/history").json()
    assert [r["date"] for r in rows] == ["2026-11-20", "2026-11-23", "2026-11-24"]
    assert rows[0]["total_cad"] == "100000.00"
    assert rows[1]["total_cad"] == "125000.00"
    only = client.get("/api/overview/history", params={"kind": "DAY"}).json()
    assert only == [{"date": "2026-11-23", "total_cad": "25000.00"}]
    assert client.get("/api/overview/history", params={"range": "5Y"}).status_code == 422


class _Loss:
    pnl_cad = Decimal("-123.45")
    limit_cad = Decimal(500)
    reached = False


def test_day_today_change_is_the_live_day_pnl_and_falls_back(client, monkeypatch):
    did = _day(client)
    monkeypatch.setattr("invstr.services.overview.daily_loss", lambda *a, **k: _Loss())
    rows = {r["id"]: r for r in client.get("/api/accounts").json()}
    assert rows[did]["today_change_cad"] == "-123.45"
    ov = client.get("/api/overview").json()
    assert ov["accounts"][1]["today_change_cad"] == "-123.45"
    assert ov["groups"]["DAY"]["today_change_cad"] == "-123.45"
    assert rows[1]["today_change_cad"] == "0.00"  # investing unchanged

    def boom(*a, **k):
        raise LossUnknown

    monkeypatch.setattr("invstr.services.overview.daily_loss", boom)
    rows = {r["id"]: r for r in client.get("/api/accounts").json()}
    assert rows[did]["today_change_cad"] == "0.00"
