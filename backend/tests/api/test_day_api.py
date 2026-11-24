"""Day trading HTTP API: accounts and settings, bracket orders, preview, replays, strategy
kinds, the DAY comparison and the hidden REPLAY accounts."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.api import routes_day
from invstr.calendar import TORONTO
from invstr.models import (
    Account,
    DayEvent,
    DayOrder,
    DayReplay,
    DayScan,
    FxRate,
    Position,
    Strategy,
    Trade,
)
from tests.api.test_api import db, make_client
from tests.day.test_orders import MON, mb, symbol, utc

MON_10 = datetime(2026, 11, 23, 10, 0, tzinfo=TORONTO)


@pytest.fixture
def client(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(routes_day, "launch_replay", lambda state, replay_id: launched.append(replay_id))
    with make_client(tmp_path, now=MON_10) as c:
        c.launched = launched
        with db(c) as s:
            s.add(FxRate(date=date(2026, 11, 20), usd_cad=Decimal("1.40"), source="t"))
            s.commit()
        yield c


def day_acct(client, name="Day", **extra) -> int:
    r = client.post("/api/accounts", json={"name": name, "kind": "DAY", "starting_cash_cad": "25000",
                                           **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def stock(client, ticker="AAA", ccy="CAD", close=100.0) -> int:
    with db(client) as s:
        sym = symbol(s, ticker, ccy, close)
        s.commit()
        return sym.id


def day_strategy_id(client, name="ORB + VWAP") -> int:
    with db(client) as s:
        return s.scalar(select(Strategy.id).where(Strategy.name == name))


TICKET = {"order_type": "MARKET", "shares": "10", "stop": {"kind": "PCT", "pct": 1},
          "target": {"kind": "R", "r": 2}}


# --- accounts and settings ----------------------------------------------------------------


def test_create_day_account_with_settings_and_both_currencies(client):
    r = client.post("/api/accounts", json={
        "name": "Day", "kind": "DAY", "starting_cash_cad": "25000", "starting_cash_usd": "10000",
        "day_settings": {"max_trades_per_day": 4, "no_buys_after": "14:00"}})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["kind"] == "DAY"
    s = client.get(f"/api/accounts/{aid}/day-settings").json()
    assert s["max_trades_per_day"] == 4 and s["no_buys_after"] == "14:00"
    assert s["max_open_positions"] == 5 and s["max_daily_loss_kind"] == "PCT"
    assert s["sell_at_close"] is True and s["sell_at_close_from"] is None
    with db(client) as d:
        acc = d.get(Account, aid)
        assert acc.kind == "DAY" and str(acc.risk_pct) == "0.5"
    live = client.get(f"/api/day/accounts/{aid}/live").json()
    assert live["cash"] == {"CAD": "25000.00", "USD": "10000.00"}
    kinds = {r["account_id"]: r["kind"] for r in client.get("/api/accounts/summary").json()}
    assert kinds[aid] == "DAY" and kinds[1] == "INVESTING"


def test_create_account_validation(client):
    bad = client.post("/api/accounts", json={"name": "D", "kind": "DAY",
                                             "day_settings": {"no_buys_after": "25:99"}})
    assert bad.status_code == 422 and "no_buys_after" in bad.json()["detail"]
    assert client.post("/api/accounts", json={"name": "D", "kind": "DAY",
                                              "day_settings": {"nope": 1}}).status_code == 422
    assert client.post("/api/accounts", json={"name": "I", "starting_cash_usd": "5"}
                       ).status_code == 422  # USD cash is for day accounts
    assert client.post("/api/accounts", json={"name": "I", "day_settings": {}}
                       ).status_code == 422
    assert client.post("/api/accounts", json={"name": "X", "kind": "REPLAY"}).status_code == 422
    day_acct(client, "Taken")
    assert client.post("/api/accounts", json={"name": "Taken", "kind": "DAY"}).status_code == 409
    with db(client) as d:  # nothing half created
        assert d.scalar(select(Account.id).where(Account.name == "D")) is None


def test_patch_day_settings_validates(client):
    aid = day_acct(client)
    url = f"/api/accounts/{aid}/day-settings"
    r = client.patch(url, json={"max_trades_per_day": 3, "slippage_pct": "0.1",
                                "sell_at_close": False})
    assert r.status_code == 200, r.text
    assert r.json()["max_trades_per_day"] == 3 and r.json()["slippage_pct"] == "0.1"
    assert r.json()["sell_at_close"] is False
    assert r.json()["sell_at_close_from"] is not None  # takes effect at the next close
    for body in ({"no_buys_after": "9:5"}, {"no_buys_after": "24:00"},
                 {"max_daily_loss_kind": "PCT", "max_daily_loss_value": "101"},
                 {"max_position_pct": "0"}, {"max_position_pct": "101"},
                 {"slippage_pct": "100"}, {"max_trades_per_day": 0},
                 {"max_trades_per_day": "x"}, {"sell_at_close": "yes"}, {"bogus": 1}):
        r = client.patch(url, json=body)
        assert r.status_code == 422, (body, r.text)
    assert client.get(url).json()["max_trades_per_day"] == 3  # refusals changed nothing
    assert client.patch("/api/accounts/99/day-settings", json={}).status_code == 404
    assert client.get("/api/accounts/1/day-settings").status_code == 422  # not a day account
    assert client.patch("/api/accounts/1/day-settings", json={}).status_code == 422


# --- orders -------------------------------------------------------------------------------


def test_bracket_placed_then_cancelled(client):
    aid, sym = day_acct(client), stock(client)
    r = client.post(f"/api/day/accounts/{aid}/orders", json={**TICKET, "symbol_id": sym})
    assert r.status_code == 201, r.text
    o = r.json()
    assert (o["status"], o["side"], o["shares"], o["ticker"]) == ("PENDING", "BUY", "10", "AAA")
    assert o["stop"] == {"kind": "PCT", "pct": 1.0, "level": None, "price": None,
        "buffer_pct": 0.0}
    assert client.delete(f"/api/day/accounts/{aid}/orders/{o['id']}").status_code == 204
    with db(client) as d:
        assert d.get(DayOrder, o["id"]).status == "CANCELLED"
    assert client.delete(f"/api/day/accounts/{aid}/orders/{o['id']}").status_code == 409
    assert client.delete(f"/api/day/accounts/{aid}/orders/999").status_code == 404
    live = client.get(f"/api/day/accounts/{aid}/live").json()
    assert live["limits"]["trades"]["used"] == 0


def test_bracket_refusals(client):
    aid, sym = day_acct(client, "Few", day_settings={"max_open_positions": 1}), stock(client)
    url = f"/api/day/accounts/{aid}/orders"
    assert client.post(url, json={**TICKET, "symbol_id": sym}).status_code == 201
    r = client.post(url, json={**TICKET, "symbol_id": sym})  # a second one: over the open limit
    assert r.status_code == 422 and r.json() == {"detail": "1 open would be exceeded"}
    assert client.post(url, json={**TICKET, "symbol_id": sym, "shares": "0"}).status_code == 422
    limit = client.post(url, json={**TICKET, "symbol_id": sym, "order_type": "LIMIT"})
    assert limit.status_code == 422  # a limit order needs a price
    assert client.post(url, json={**TICKET, "symbol_id": 999}).status_code == 404
    with db(client) as d:
        assert len(list(d.scalars(select(DayOrder)))) == 1
    assert client.post("/api/day/accounts/99/orders", json={**TICKET, "symbol_id": sym}
                       ).status_code == 404
    # an investing account takes no bracket
    wrong = client.post("/api/day/accounts/1/orders", json={**TICKET, "symbol_id": sym})
    assert wrong.status_code == 422 and "day" in wrong.json()["detail"]
    assert client.get("/api/day/accounts/1/live").status_code == 422


def test_risk_sized_bracket(client):
    aid, sym = day_acct(client), stock(client)
    body = {k: v for k, v in TICKET.items() if k != "shares"}
    r = client.post(f"/api/day/accounts/{aid}/orders", json={**body, "symbol_id": sym})
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["shares"]) > 0


def test_preview_returns_the_numbers_and_never_writes(client):
    aid, sym = day_acct(client), stock(client)
    url = f"/api/day/accounts/{aid}/orders/preview"
    r = client.post(url, json={**TICKET, "symbol_id": sym})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["refused"] is None and p["shares"] == "10"
    # the engine fills at the price plus 0.05% slippage: 100.05
    assert p["stop"] == "99.0495" and p["target"] == "102.0510"
    assert p["risk_cad"] == "10.01"
    assert Decimal(p["est_cost_cad"]) > Decimal(1000) and p["warnings"] == []
    with db(client) as d:
        assert d.scalar(select(DayOrder.id)) is None
        assert d.scalar(select(DayEvent.id)) is None
    sized = client.post(url, json={**{k: v for k, v in TICKET.items() if k != "shares"},
                                   "symbol_id": sym}).json()
    assert sized["refused"] is None and Decimal(sized["shares"]) > 0
    lvl = client.post(url, json={**TICKET, "symbol_id": sym,
                                 "target": {"kind": "LEVEL", "level": "vwap"}}).json()
    assert lvl["target"] is None and lvl["warnings"]
    price = client.post(url, json={**TICKET, "symbol_id": sym, "stop": {"kind": "PRICE", "price": 98.5},
                                   "target": {"kind": "PRICE", "price": 103}}).json()
    assert price["stop"] == "98.5000" and price["target"] == "103.0000" and price["warnings"] == []
    wrong = client.post(url, json={**TICKET, "symbol_id": sym, "stop": {"kind": "PRICE", "price": 101},
                                   "target": {"kind": "PRICE", "price": 100}}).json()
    assert wrong["target"] is None and len(wrong["warnings"]) == 2
    with db(client) as d:
        assert d.scalar(select(DayOrder.id)) is None


def test_preview_says_why_it_is_refused(client):
    aid, sym = day_acct(client, "Few", day_settings={"max_open_positions": 1}), stock(client)
    client.post(f"/api/day/accounts/{aid}/orders", json={**TICKET, "symbol_id": sym})
    p = client.post(f"/api/day/accounts/{aid}/orders/preview",
                    json={**TICKET, "symbol_id": sym})
    assert p.status_code == 200
    assert p.json()["refused"] == "1 open would be exceeded" and p.json()["shares"] is None
    with db(client) as d:
        assert len(list(d.scalars(select(DayOrder)))) == 1
    assert client.post("/api/day/accounts/1/orders/preview",
                       json={**TICKET, "symbol_id": sym}).status_code == 422


def test_sell_now_and_live_trade_fields(client):
    aid, sym = day_acct(client), stock(client)
    with db(client) as d:
        from invstr.accounts import day_settings
        from invstr.day.engine import process_bar
        from invstr.day.orders import BracketRequest, place_bracket
        from invstr.day.rules import StopSpec, TargetSpec
        order = place_bracket(d, aid, BracketRequest(
            symbol_id=sym, shares=Decimal(10), risk_sized=False, order_type="MARKET",
            limit_price=None, stop=StopSpec(kind="PCT", pct=1), target=TargetSpec()),
            at=utc("09:45"))
        process_bar(d, aid, sym, mb("09:46", 100.0), settings=day_settings(d, aid),
                    close_ts=datetime(2026, 11, 23, 21, 0), day_df=None)
        pid = order.position_id
        d.commit()
    assert pid is not None
    r = client.post(f"/api/day/accounts/{aid}/positions/{pid}/sell")
    assert r.status_code == 201, r.text
    assert (r.json()["side"], r.json()["reason"], r.json()["status"]) == ("SELL", "MANUAL", "PENDING")
    assert client.post(f"/api/day/accounts/{aid}/positions/{pid}/sell").status_code == 409
    assert client.post(f"/api/day/accounts/{aid}/positions/999/sell").status_code == 404
    with db(client) as d:
        from invstr.accounts import day_settings
        from invstr.day.engine import process_bar
        process_bar(d, aid, sym, mb("10:01", 100.5), settings=day_settings(d, aid),
                    close_ts=datetime(2026, 11, 23, 21, 0), day_df=None)
        d.commit()
    t = client.get(f"/api/day/accounts/{aid}/live").json()["trades"]
    assert len(t) == 1 and t[0]["reason"] == "MANUAL"
    assert t[0]["filled_at"] == "2026-11-23T15:01:00"


def test_scans_by_date(client):
    sym = stock(client)
    with db(client) as d:
        d.add(DayScan(date=MON, market="CA", symbol_id=sym, rank=1, gap_pct=3.0,
                      rel_volume=2.0, source="t", reason="gap"))
        d.commit()
    rows = client.get("/api/day/scans?date=2026-11-23").json()
    assert [(r["ticker"], r["rank"], r["market"]) for r in rows] == [("AAA", 1, "CA")]
    assert client.get("/api/day/scans?date=2026-11-20").json() == []
    assert len(client.get("/api/day/scans").json()) == 1  # today
    assert client.get("/api/day/scans?date=nope").status_code == 422


# --- replays ------------------------------------------------------------------------------


def test_replay_start_409_detail_delete(client):
    sid = day_strategy_id(client)
    r = client.post("/api/day/replays", json={"strategy_id": sid, "days": 3})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "QUEUED" and rep["days_requested"] == 3 and rep["strategy"]
    assert client.launched == [rep["id"]]  # started once, after the commit
    again = client.post("/api/day/replays", json={"strategy_id": sid, "days": 3})
    assert again.status_code == 409 and client.launched == [rep["id"]]
    assert client.get(f"/api/day/replays/{rep['id']}").json()["status"] == "QUEUED"
    assert [x["id"] for x in client.get("/api/day/replays").json()] == [rep["id"]]
    assert client.delete(f"/api/day/replays/{rep['id']}").status_code == 409  # running
    assert client.get("/api/day/replays/999").status_code == 404
    assert client.get("/api/day/replays/999/days/2026-11-20").status_code == 404
    assert client.delete("/api/day/replays/999").status_code == 404
    with db(client) as d:
        row = d.get(DayReplay, rep["id"])
        row.status = "DONE"
        acc_id = row.account_id
        d.commit()
    assert client.delete(f"/api/day/replays/{rep['id']}").status_code == 204
    with db(client) as d:
        assert d.get(DayReplay, rep["id"]) is None and d.get(Account, acc_id) is None


def test_stop_a_running_replay(client):
    r = client.post("/api/day/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    rid = r.json()["id"]
    stopped = client.post(f"/api/day/replays/{rid}/stop")
    assert stopped.status_code == 200 and stopped.json()["stop_requested"] is True
    with db(client) as d:
        d.get(DayReplay, rid).status = "STOPPED"
        d.commit()
    assert client.post(f"/api/day/replays/{rid}/stop").status_code == 409
    assert client.post("/api/day/replays/999/stop").status_code == 404


def test_replay_validation(client):
    sid = day_strategy_id(client)
    assert client.post("/api/day/replays", json={"strategy_id": sid, "days": 0}).status_code == 422
    assert client.post("/api/day/replays", json={"strategy_id": 1}).status_code == 422  # investing
    assert client.post("/api/day/replays", json={"strategy_id": 999}).status_code == 404
    assert client.post("/api/day/replays", json={"strategy_id": sid, "account_id": 1}
                       ).status_code == 422  # settings come from a day account
    assert client.launched == []


def test_replay_uses_the_apps_sources_for_the_cut(client):
    class Short:
        name = "yahoo"

        def max_history_days(self, minutes):
            return 2

    client.app.state.replay_sources = [Short()]
    r = client.post("/api/day/replays", json={"strategy_id": day_strategy_id(client), "days": 5})
    assert r.status_code == 201 and "2 of 5" in r.json()["source_note"]


def test_replay_day_drill_down_trades_carry_filled_at_and_reason(client):
    sym = stock(client)
    r = client.post("/api/day/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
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
    rows = client.get(f"/api/day/replays/{rid}/days/{day.isoformat()}").json()
    assert len(rows) == 1 and rows[0]["reason"] == "TARGET"
    assert rows[0]["filled_at"] == utc("10:00", day).isoformat()


# --- strategies ---------------------------------------------------------------------------


def test_strategy_listing_by_kind(client):
    inv = client.get("/api/strategies").json()
    assert inv and {r["kind"] for r in inv} == {"INVESTING"}
    day = client.get("/api/strategies?kind=DAY").json()
    assert day and {r["kind"] for r in day} == {"DAY"}
    assert all(r["rules_text"] for r in day) and "rules_text" not in inv[0]
    assert "ORB + VWAP" in {r["name"] for r in day}
    both = client.get("/api/strategies?kind=all").json()
    assert len(both) == len(inv) + len(day)
    assert client.get("/api/strategies?kind=INVESTING").json() == inv
    assert client.get("/api/strategies?kind=bogus").status_code == 422


def test_create_day_strategy_through_the_api(client):
    src = client.get("/api/strategies?kind=DAY").json()[0]
    r = client.post("/api/strategies", json={"name": "Mine", "kind": "DAY",
                                             "definition": src["definition"],
                                             "watchlist_ids": []})
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "DAY" and r.json()["rules_text"]
    bad = client.post("/api/strategies", json={"name": "Bad", "kind": "DAY",
                                               "definition": {"buy_all": []}})
    assert bad.status_code == 422


def test_run_it_live_creates_a_day_account_and_activates(client):
    sid = day_strategy_id(client)
    with db(client) as d:
        assert d.get(Strategy, sid).active is False
    r = client.post(f"/api/strategies/{sid}/test")
    assert r.status_code == 201, r.text
    assert r.json()["activated"] is True
    aid = r.json()["account_id"]
    with db(client) as d:
        acc = d.get(Account, aid)
        assert (acc.kind, acc.auto_trade, str(acc.risk_pct)) == ("DAY", True, "0.5")
        assert d.get(Strategy, sid).active is True
    assert client.get(f"/api/accounts/{aid}/settings").json()["strategy_ids"] == [sid]
    assert client.get(f"/api/day/accounts/{aid}/live").json()["cash"] == {
        "CAD": "25000.00", "USD": "25000.00"}
    assert client.get(f"/api/accounts/{aid}/day-settings").json()["max_trades_per_day"] == 10
    cash_given = client.post(f"/api/strategies/{sid}/test", json={"starting_cash_cad": "5"})
    assert cash_given.status_code == 422 and "C$25,000" in cash_given.json()["detail"]
    again = client.post(f"/api/strategies/{sid}/test").json()  # already active
    assert again["activated"] is False and again["account_id"] != aid
    client.post(f"/api/strategies/{sid}/archive")
    assert client.post(f"/api/strategies/{sid}/test").status_code == 409


def test_investing_test_unchanged(client):
    r = client.post("/api/strategies/1/test")
    assert r.status_code == 201 and set(r.json()) == {"account_id", "name"}
    with db(client) as d:
        assert d.get(Account, r.json()["account_id"]).kind == "INVESTING"


# --- compare, and REPLAY stays hidden -----------------------------------------------------


def test_compare_day_lists_day_accounts_only_with_trades_per_day(client):
    sid = day_strategy_id(client)
    day = client.post(f"/api/strategies/{sid}/test").json()["account_id"]
    client.post("/api/day/replays", json={"strategy_id": sid, "days": 2})
    default = client.get("/api/compare?include_all=true").json()
    assert all(r["account_id"] != day for r in default)
    assert "trades_per_day" not in default[0]
    rows = client.get("/api/compare?kind=DAY").json()
    assert [r["account_id"] for r in rows] == [day]
    assert {"series", "return_pct", "stats", "trades_per_day", "strategies"} <= set(rows[0])
    assert rows[0]["trades_per_day"] is None  # no trades yet
    with db(client) as d:
        replay_acc = d.scalar(select(DayReplay.account_id))
    assert replay_acc not in {r["account_id"] for r in client.get("/api/compare?kind=DAY&include_all=true").json()}
    assert client.get("/api/compare?kind=nope").status_code == 422


def test_replay_accounts_are_hidden_everywhere_the_ui_lists_accounts(client):
    sid = day_strategy_id(client)
    client.post("/api/day/replays", json={"strategy_id": sid, "days": 2})
    with db(client) as d:
        rep_acc = d.scalar(select(DayReplay.account_id))
        assert d.get(Account, rep_acc).kind == "REPLAY"
    assert rep_acc not in [r["id"] for r in client.get("/api/accounts").json()]
    summary = client.get("/api/accounts/summary").json()
    assert rep_acc not in [r["account_id"] for r in summary]
    assert summary[-1]["total_cad"] == "100000.00"  # the replay's C$25,000 is not in the total
    card = next(r for r in client.get("/api/strategies?kind=DAY").json() if r["id"] == sid)
    assert card["accounts"] == []  # the replay account is not an account of the strategy


def test_account_list_carries_kind(client):
    aid = day_acct(client)
    assert {r["id"]: r["kind"] for r in client.get("/api/accounts").json()} == {
        1: "INVESTING", aid: "DAY"}


def test_replay_thread_failure_marks_the_replay_failed(client, monkeypatch):
    monkeypatch.undo()  # the real launch_replay, with run_replay failing before its own try
    def boom(*a, **k):
        raise RuntimeError("no luck")
    monkeypatch.setattr(routes_day, "run_replay", boom)
    r = client.post("/api/day/replays", json={"strategy_id": day_strategy_id(client), "days": 2})
    assert r.status_code == 201
    import time
    for _ in range(100):
        got = client.get(f"/api/day/replays/{r.json()['id']}").json()
        if got["status"] == "FAILED":
            break
        time.sleep(0.05)
    assert got["status"] == "FAILED" and got["message"] == "no luck"


def test_deleting_a_day_account_waits_for_the_live_loop(client):
    from invstr.day.live import DAY_LOCK

    acc = day_acct(client)
    assert DAY_LOCK.acquire()
    try:
        r = client.delete(f"/api/accounts/{acc}")
    finally:
        DAY_LOCK.release()
    assert (r.status_code, r.json()["detail"]) == (
        409, "the day-trading loop is processing a minute, try again shortly")
    assert client.delete(f"/api/accounts/{acc}").status_code == 204


def test_owner_order_route_refuses_a_replay_account(client):
    with db(client) as s:
        from invstr.accounts import create_account
        acc = create_account(s, "Replay", kind="REPLAY")
        s.commit()
        aid = acc.id
    sym = stock(client)
    r = client.post(f"/api/accounts/{aid}/orders", json={
        "side": "BUY", "symbol_id": sym, "order_type": "MARKET", "tif": "DAY", "shares": "1"})
    assert r.status_code == 422, r.text
