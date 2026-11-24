"""Claude's day-trading tools: read views, DAY strategies, replays and the no-day-orders rule."""

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from invstr.day.library import DAY_LIBRARY
from invstr.mcp import write_tools
from invstr.mcp.server import build_mcp
from invstr.models import (
    Account,
    ClaudeAction,
    DayReplay,
    DayScan,
    IntradayBar,
    Strategy,
    Symbol,
    Watchlist,
    WatchlistItem,
)
from invstr.services.strategies import start_day_test
from tests.mcp.conftest import NOW, call, tool_names

REASON = "Try the opening range breakout"
ORB = DAY_LIBRARY[0][1]


@pytest.fixture
def wserver(app):
    return build_mcp(app.state, "write")


@pytest.fixture
def launched(monkeypatch):
    ids = []
    monkeypatch.setattr(write_tools, "launch_replay", lambda state, rid: ids.append(rid))
    return ids


def day_strategy_id(app, name="ORB + VWAP") -> int:
    with app.state.session_factory() as s:
        return s.scalar(select(Strategy.id).where(Strategy.name == name))


def make_day_account(app, name="Day"):
    with app.state.session_factory() as s:
        acc, _ = start_day_test(s, day_strategy_id(app), name=name, today=NOW.date())
        s.commit()
        return acc.id


def preview(server, tool, **args):
    err, out = call(server, tool, **args)
    assert not err, out
    return out


def apply(server, tool, **args):
    p = preview(server, tool, **args)
    err, out = call(server, tool, token=p["token"], summary=p["summary"], **args)
    assert not err, out
    return p, out


def test_create_day_strategy_attributed(app, wserver):
    p, out = apply(wserver, "create_strategy", name="Claude ORB", definition=ORB,
                   kind="DAY", reason=REASON)
    assert "opening range" in p["summary"].lower() or "OR" in p["summary"]
    with app.state.session_factory() as s:
        st = s.get(Strategy, out["strategy_id"])
        assert (st.kind, st.created_by, st.reason) == ("DAY", "claude", REASON)
        assert s.scalar(select(func.count()).select_from(ClaudeAction)) == 1


def test_invalid_day_definition_refused_in_preview(wserver):
    bad = {**ORB, "entry_from": "09:00"}
    err, text = call(wserver, "create_strategy", name="Bad", definition=bad, kind="DAY",
                     reason=REASON)
    assert err and "invalid strategy definition" in text


def test_pause_and_duplicate_day_strategy(app, wserver):
    sid = day_strategy_id(app)
    p, _ = apply(wserver, "duplicate_strategy", strategy_id=sid, reason=REASON)
    assert "ORB + VWAP (copy)" in p["summary"]
    apply(wserver, "update_strategy", strategy_id=sid, definition={**ORB, "entry_until": "11:00"},
          reason=REASON)
    apply(wserver, "set_strategy_active", strategy_id=sid, active=True, reason=REASON)
    apply(wserver, "archive_strategy", strategy_id=sid, reason=REASON)


def test_day_test_summary_lists_cash_limits_and_activation(app, wserver):
    sid = day_strategy_id(app)  # seeded paused
    p = preview(wserver, "start_strategy_test", strategy_id=sid, reason=REASON)
    for text in ("C$25,000", "US$25,000", "10 trades", "5 open", "15:30", "will be activated"):
        assert text in p["summary"], p["summary"]
    _, out = apply(wserver, "start_strategy_test", strategy_id=sid, reason=REASON)
    with app.state.session_factory() as s:
        assert s.get(Account, out["account_id"]).kind == "DAY"
        assert s.get(Strategy, sid).active


def test_day_test_rejects_starting_cash(app, wserver):
    err, text = call(wserver, "start_strategy_test", strategy_id=day_strategy_id(app),
                     starting_cash_cad="1000", reason=REASON)
    assert err and "25,000" in text


def test_place_order_on_day_account_refused(app, wserver):
    acc = make_day_account(app)
    err, text = call(wserver, "place_paper_order", account_id=acc, ticker_or_symbol_id="AAA",
                     side="BUY", shares="1", reason=REASON)
    assert err and "bracket orders" in text


def test_no_day_order_tools(app):
    names = tool_names(build_mcp(app.state, "write"))
    assert not {n for n in names if "bracket" in n or "day_order" in n or "sell" in n}
    assert {"get_day_live", "get_day_scans", "list_replays", "get_replay", "get_intraday",
            "start_replay"} <= names
    assert not {"start_replay"} & tool_names(build_mcp(app.state, "read"))


def test_start_replay_two_step(app, wserver, launched):
    sid = day_strategy_id(app)
    p = preview(wserver, "start_replay", strategy_id=sid, days=20, reason=REASON)
    assert "over 7 of 20 days" in p["summary"]
    assert "Yahoo keeps 7 days of 1-minute prices" in p["summary"]
    assert "stocks: all watchlists (" in p["summary"]
    assert "morning scan US + CA, top 20 a day per market" in p["summary"]
    assert "broader list" not in p["summary"]
    with app.state.session_factory() as s:
        assert s.scalar(select(func.count()).select_from(DayReplay)) == 0
    err, out = call(wserver, "start_replay", strategy_id=sid, days=20, reason=REASON,
                    token=p["token"], summary=p["summary"])
    assert not err, out
    assert launched == [out["replay_id"]]
    with app.state.session_factory() as s:
        rep = s.get(DayReplay, out["replay_id"])
        assert (rep.created_by, rep.reason) == ("claude", REASON)
        assert s.scalar(select(func.count()).select_from(ClaudeAction)) == 1


def test_start_replay_refused_while_running(app, wserver, launched):
    sid = day_strategy_id(app)
    apply(wserver, "start_replay", strategy_id=sid, reason=REASON)
    err, text = call(wserver, "start_replay", strategy_id=sid, reason=REASON)
    assert err and "a replay is already running" in text


def test_read_tools_live_scans_replays(app, wserver, launched):
    acc = make_day_account(app)
    server = build_mcp(app.state, "read")
    live = preview(server, "get_day_live", account_id=acc)
    assert live["limits"]["trades"]["limit"] == 10
    err, text = call(server, "get_day_live", account_id=1)
    assert err and "not a day-trading account" in text

    with app.state.session_factory() as s:
        sym = s.scalar(select(Symbol))
        s.add(DayScan(date=NOW.date(), market="US", rank=1, symbol_id=sym.id, gap_pct=2.0,
                      rel_volume=3.0, source="yahoo", reason="gap"))
        s.commit()
    scans = preview(server, "get_day_scans")
    assert scans["scans"][0]["rank"] == 1

    _, out = apply(wserver, "start_replay", strategy_id=day_strategy_id(app), reason=REASON)
    listed = preview(server, "list_replays")["replays"]
    assert [r["id"] for r in listed] == [out["replay_id"]]
    assert preview(server, "get_replay", replay_id=out["replay_id"])["id"] == out["replay_id"]
    err, _ = call(server, "get_replay", replay_id=999)
    assert err


def test_get_replay_positions_and_sides(app, wserver, launched):
    server = build_mcp(app.state, "read")
    _, out = apply(wserver, "start_replay", strategy_id=day_strategy_id(app), reason=REASON)
    rid = out["replay_id"]
    plain = preview(server, "get_replay", replay_id=rid)
    assert "positions" not in plain and "sides" in plain
    with_pos = preview(server, "get_replay", replay_id=rid, positions=True)
    assert with_pos["positions"] == []
    with app.state.session_factory() as s:
        s.get(DayReplay, rid).status = "DONE"
        s.commit()
    done = preview(server, "get_replay", replay_id=rid)
    assert set(done["sides"]) >= {"CAD", "USD"}
    # headline figures only: no daily lines for Claude (the REST detail keeps them)
    assert all("series" not in side for side in done["sides"].values())
    assert {"gain", "pct", "start_value", "end_value", "moved_in", "moved_out"} <= set(
        done["sides"]["CAD"])
    assert "series" in app_client_detail(app, rid)["sides"]["CAD"]


def app_client_detail(app, rid):
    from invstr.services.replays import replay_detail
    with app.state.session_factory() as s:
        return replay_detail(s, rid)


def test_headline_sides_drop_buy_and_hold_lines():
    from invstr.mcp.read_tools import _headline_sides
    side = {"gain": "1.00", "series": [{"date": "2026-06-01"}],
            "buy_and_hold": {"gain": "2.00", "pct": "1.00", "series": [{"date": "2026-06-01"}]}}
    out = _headline_sides({"id": 1, "series": [1], "sides": {"CAD": side,
                                                            "USD": {**side, "buy_and_hold": None}}})
    assert out["sides"]["CAD"] == {"gain": "1.00", "buy_and_hold": {"gain": "2.00", "pct": "1.00"}}
    assert out["sides"]["USD"] == {"gain": "1.00", "buy_and_hold": None}
    assert out["series"] == [1]  # the combined line is unchanged
    assert _headline_sides({"sides": None}) == {"sides": None}


def test_read_tools_hide_replay_accounts_and_filter_kind(app, wserver, launched):
    acc = make_day_account(app)
    _, out = apply(wserver, "start_replay", strategy_id=day_strategy_id(app), reason=REASON)
    with app.state.session_factory() as s:
        rid = s.get(DayReplay, out["replay_id"]).account_id
    server = build_mcp(app.state, "read")
    accounts = preview(server, "list_accounts")["accounts"]
    assert rid not in {a["id"] for a in accounts}
    assert {a["id"]: a["kind"] for a in accounts}[acc] == "DAY"
    err, text = call(server, "get_account", account_id=rid)
    assert err and "not found" in text
    day = preview(server, "list_strategies", kind="DAY")["strategies"]
    assert day and {r["kind"] for r in day} == {"DAY"}
    inv = preview(server, "list_strategies", kind="INVESTING")["strategies"]
    assert {r["kind"] for r in inv} == {"INVESTING"}
    assert [a["account_id"] for a in preview(server, "compare_strategies", kind="DAY",
                                              include_all=True)["accounts"]] == [acc]


def add_session(app, ticker="AAA", day=date(2026, 11, 20), n=40):
    with app.state.session_factory() as s:
        sym = s.scalar(select(Symbol).where(Symbol.ticker == ticker))
        t0 = datetime(day.year, day.month, day.day, 14, 30)  # 09:30 Toronto
        for i in range(n):
            p = 10 + i * 0.01
            s.add(IntradayBar(symbol_id=sym.id, ts=t0 + timedelta(minutes=i), open=p,
                              high=p + 0.02, low=p - 0.02, close=p + 0.01, volume=1000,
                              source="yahoo"))
        s.commit()
        return sym.id


def test_get_intraday(app):
    sid = add_session(app)
    server = build_mcp(app.state, "read")
    out = preview(server, "get_intraday", ticker_or_symbol_id="AAA")
    assert out["date"] == "2026-11-20" and out["bar_minutes"] == 1 and out["symbol_id"] == sid
    assert len(out["bars"]) == 40
    assert out["bars"][0]["vwap"] == pytest.approx(10.0, abs=0.05)
    assert out["opening_range"]["high"] == pytest.approx(10.06, abs=1e-6)
    assert out["bars"][-1]["rel_volume"] is None  # no earlier sessions stored
    five = preview(server, "get_intraday", ticker_or_symbol_id="AAA", bar_minutes=5)
    assert len(five["bars"]) == 8
    err, text = call(server, "get_intraday", ticker_or_symbol_id="AAA", bar_minutes=3)
    assert err and "bar_minutes" in text
    err, text = call(server, "get_intraday", ticker_or_symbol_id="AAA", date="2026-11-19")
    assert err and "no intraday bars" in text


def invest_strategy_id(app) -> int:
    with app.state.session_factory() as s:
        return s.scalar(select(Strategy.id).where(Strategy.kind == "INVESTING").order_by(Strategy.id))


def test_start_replay_investment_two_step(app, wserver, launched):
    sid = invest_strategy_id(app)
    p = preview(wserver, "start_replay", strategy_id=sid, reason=REASON)
    assert "Investing replay" in p["summary"] and "over 6 months" in p["summary"]
    assert "stocks: all watchlists (" in p["summary"] and "fixed stocks)" in p["summary"]
    assert "morning scan" not in p["summary"]
    assert "C$25,000.00 + US$25,000.00" in p["summary"]
    with app.state.session_factory() as s:
        assert s.scalar(select(func.count()).select_from(DayReplay)) == 0
    err, out = call(wserver, "start_replay", strategy_id=sid, reason=REASON,
                    token=p["token"], summary=p["summary"])
    assert not err, out
    assert launched == [out["replay_id"]]
    with app.state.session_factory() as s:
        rep = s.get(DayReplay, out["replay_id"])
        assert (rep.kind, rep.months, rep.created_by) == ("INVESTING", 6, "claude")


def test_start_replay_investment_options_and_errors(app, wserver, launched):
    sid = invest_strategy_id(app)
    p = preview(wserver, "start_replay", strategy_id=sid, months=3, broader=True,
                cash_cad="10000", cash_usd="0", reason=REASON)
    assert "over 3 months" in p["summary"] and "S&P 500 + TSX 60" in p["summary"]
    assert "C$10,000.00 + US$0.00" in p["summary"]
    err, text = call(wserver, "start_replay", strategy_id=sid, months=99, reason=REASON)
    assert err and "months must be between 1 and 36" in text
    err, text = call(wserver, "start_replay", strategy_id=sid, scan_on=True, scan_top_n=0,
                     reason=REASON)
    assert err and "scan_top_n must be a whole number from 1 to 50" in text
    err, text = call(wserver, "start_replay", strategy_id=sid, watchlists_all=False,
                     reason=REASON)
    assert err and "no stocks to buy" in text
    assert launched == []


def test_start_replay_refuses_a_scan_only_outside_the_strategys_markets(app, wserver, launched):
    sid = day_strategy_id(app)
    with app.state.session_factory() as s:
        st = s.get(Strategy, sid)
        st.definition = {**st.definition, "markets": ["US"]}
        s.commit()
    err, text = call(wserver, "start_replay", strategy_id=sid, watchlists_all=False,
                     scan_on=True, scan_markets=["CA"], reason=REASON)
    assert err and "no stocks to buy" in text
    assert launched == []


def test_start_replay_preview_lists_the_stock_choice(app, wserver, launched):
    with app.state.session_factory() as s:
        wl = Watchlist(name="Tech")
        s.add(wl)
        s.flush()
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=s.scalar(select(Symbol.id))))
        s.commit()
        wl_id = wl.id
    p = preview(wserver, "start_replay", strategy_id=invest_strategy_id(app), reason=REASON,
                watchlists_all=False, watchlist_ids=[wl_id], scan_on=True,
                scan_markets=["CA"], scan_top_n=5, broader=True)
    assert ("stocks: watchlists Tech (1 stock); morning scan CA, top 5 a day per market; "
            "broader list (S&P 500 + TSX 60)") in p["summary"]
    _, out = apply(wserver, "start_replay", strategy_id=invest_strategy_id(app),
                   reason=REASON, watchlists_all=False, watchlist_ids=[wl_id], scan_on=True,
                   scan_markets=["CA"], scan_top_n=5, broader=True)
    with app.state.session_factory() as s:
        rep = s.get(DayReplay, out["replay_id"])
        assert (rep.watchlists_all, rep.watchlist_ids, rep.scan_on, rep.scan_markets,
                rep.scan_top_n, rep.broader) == (False, [wl_id], True, ["CA"], 5, True)


def test_read_tools_list_both_kinds_and_month_trades(app, wserver, launched):
    _, day = apply(wserver, "start_replay", strategy_id=day_strategy_id(app), reason=REASON)
    with app.state.session_factory() as s:
        s.get(DayReplay, day["replay_id"]).status = "DONE"
        s.commit()
    _, inv = apply(wserver, "start_replay", strategy_id=invest_strategy_id(app), reason=REASON)
    server = build_mcp(app.state, "read")
    listed = preview(server, "list_replays")["replays"]
    assert [(r["id"], r["kind"]) for r in listed] == [(inv["replay_id"], "INVESTING"),
                                                      (day["replay_id"], "DAY")]
    got = preview(server, "get_replay", replay_id=inv["replay_id"], month="2026-11")
    assert got["kind"] == "INVESTING" and got["month_trades"] == []
    err, text = call(server, "get_replay", replay_id=inv["replay_id"], month="bad")
    assert err and "YYYY-MM" in text


def test_start_replay_refuses_huge_starting_cash(app, wserver, launched):
    sid = invest_strategy_id(app)
    for key in ("cash_cad", "cash_usd"):
        err, text = call(wserver, "start_replay", strategy_id=sid, months=1, reason=REASON,
                         **{key: "1e400"})
        assert err and "1000000000" in text.replace(",", ""), text
    with app.state.session_factory() as s:
        assert s.scalar(select(func.count()).select_from(DayReplay)) == 0
