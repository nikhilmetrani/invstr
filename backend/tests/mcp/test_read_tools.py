import pytest
from sqlalchemy import select

from invstr.models import Symbol, Watchlist, WatchlistItem
from invstr.strategy.text import describe_strategy
from tests.mcp.conftest import call, tool_names

READ_TOOLS = {"list_accounts", "get_account", "get_trades", "get_value_history", "list_strategies",
              "compare_strategies", "get_signals", "list_plans", "get_stock", "get_status",
              "get_cash_ledger", "claude_scorecard", "claude_actions", "get_day_live",
              "get_day_scans", "list_replays", "get_replay", "get_intraday",
              "get_research", "list_watchlists"}


def test_read_mode_lists_exactly_the_read_tools(server):
    assert tool_names(server) == READ_TOOLS


def test_describe_strategy_matches_the_frontend_wording():
    d = {"buy_all": [{"left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
                      "op": "below", "right": {"kind": "number", "value": 30.0}}],
         "sell_any": [{"left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
                       "op": "above", "right": {"kind": "number", "value": 70.0}},
                      {"left": {"kind": "indicator", "indicator": "close", "params": {}},
                       "op": "crosses_below", "right": {"kind": "indicator", "indicator": "sma",
                                                        "params": {"period": 50}}}],
         "stop_pct": 10.0}
    assert describe_strategy(d) == (
        "Buy when RSI 14 < 30 · Sell when RSI 14 > 70 or Close crosses below SMA 50 · Stop 10%")
    assert describe_strategy({**d, "direction": "SHORT"}) == (
        "Short when RSI 14 < 30 · Cover when RSI 14 > 70 or Close crosses below SMA 50 · Stop 10%")


def test_list_watchlists(app, server):
    with app.state.session_factory() as s:
        wid = s.scalar(select(Watchlist.id).where(Watchlist.name == "Main"))
        sid = s.scalar(select(Symbol.id).order_by(Symbol.id))
        if s.get(WatchlistItem, (wid, sid)) is None:
            s.add(WatchlistItem(watchlist_id=wid, symbol_id=sid))
        s.commit()
    err, out = call(server, "list_watchlists")
    assert not err
    main = next(w for w in out["watchlists"] if w["name"] == "Main")
    assert {"symbol_id", "ticker", "exchange", "currency", "name"} <= set(main["stocks"][0])
    assert main["used_by"] and {u["how"] for u in main["used_by"]} <= {"chosen", "all watchlists"}


def test_list_accounts(server):
    err, out = call(server, "list_accounts")
    assert not err
    [a] = out["accounts"]
    assert a["id"] == 1 and a["name"] == "Paper account"
    assert a["total_cad"] == "100099.00"  # 99600 cash + 10 shares at 49.90
    assert a["cad_cash"] == "99600.00" and a["usd_cash"] == "0.00"
    assert "change_pct" in a
    assert (a["watchlists_all"], a["watchlist_ids"], a["scan_on"]) == (True, [], False)
    assert (a["scan_markets"], a["scan_top_n"]) == (["US", "CA"], 10)


def test_account_cash_leaves_out_short_collateral(app, server):
    from tests.paper.helpers import cash_entry, short, symbol
    with app.state.session_factory() as s:
        cash_entry(s, "USD", "600", kind="DEPOSIT")
        short(s, symbol(s, "SHRT", "USD"), "10", "100", "1500")  # +US$1,000 proceeds
        s.commit()
    err, out = call(server, "list_accounts")
    assert not err
    [a] = out["accounts"]
    assert (a["cad_cash"], a["usd_cash"]) == ("99600.00", "100.00")
    assert a["collateral"] == {"CAD": "0.00", "USD": "1500.00"}
    err, acc = call(server, "get_account", account_id=1)
    assert not err
    assert (acc["cad_cash"], acc["usd_cash"]) == ("99600.00", "100.00")
    assert acc["collateral"] == {"CAD": "0.00", "USD": "1500.00"}


def test_get_account_has_settings_holdings_with_plan_link_and_pending_orders(server):
    err, out = call(server, "get_account", account_id=1)
    assert not err
    assert out["settings"]["risk_pct"] == "1.0"
    assert out["settings"]["watchlists_all"] is True and out["settings"]["scan_on"] is False
    [h] = out["holdings"]
    assert h["ticker"] == "AAA" and h["shares"] == "10"
    assert h["stop_price"] == "36.0000"
    assert h["plan_id"] is not None
    [o] = out["pending_orders"]
    assert o["ticker"] == "AAA" and o["side"] == "BUY"


def test_get_account_unknown_is_an_error(server):
    err, msg = call(server, "get_account", account_id=99)
    assert err and "not found" in msg


def test_get_trades_pages_and_windows(server):
    err, out = call(server, "get_trades", account_id=1)
    assert not err and out["total"] == 1 and out["trades"][0]["ticker"] == "AAA"
    err, out = call(server, "get_trades", account_id=1, limit=1, offset=1)
    assert out["trades"] == [] and out["total"] == 1
    err, out = call(server, "get_trades", account_id=1, days=1)  # Friday is 3 days back
    assert out["trades"] == []


def test_get_value_history(server):
    err, out = call(server, "get_value_history", account_id=1)
    assert not err
    assert out["points"] == [{"date": "2026-11-20", "total_cad": "10100",
                              "net_deposits_cad": "10000"}]


def test_list_strategies_has_plain_words_rules(server):
    err, out = call(server, "list_strategies")
    assert not err
    st = out["strategies"][0]
    assert st["rules"] == describe_strategy(st["definition"])
    assert st["rules"].startswith("Buy when ")
    assert "locked" in st and "stats" in st
    day = [r for r in out["strategies"] if r["kind"] == "DAY"]
    assert day and all("Stop" in r["rules"] for r in day)


def test_compare_strategies(server):
    err, out = call(server, "compare_strategies", include_all=True)
    assert not err
    [row] = out["accounts"]
    assert row["account_id"] == 1


def test_get_signals_shows_per_account_state(server):
    err, out = call(server, "get_signals")  # default 5 days: the 30-day-old one is out
    assert not err
    [sig] = out["signals"]
    assert sig["ticker"] == "AAA" and sig["side"] == "BUY"
    assert sig["accounts"] == [{"account_id": 1, "account_name": "Paper account",
                                "state": "SKIPPED"}]
    err, out = call(server, "get_signals", days=60, account_id=1)
    assert len(out["signals"]) == 2
    err, out = call(server, "get_signals", strategy_id=9999)
    assert out["signals"] == [] and out["total"] == 0


def test_get_signals_pages(server):
    err, out = call(server, "get_signals", days=60, limit=1)
    assert not err and out["total"] == 2 and len(out["signals"]) == 1
    first = out["signals"][0]["id"]
    err, out = call(server, "get_signals", days=60, limit=1, offset=1)
    assert out["total"] == 2 and out["offset"] == 1 and out["signals"][0]["id"] != first


def test_get_cash_ledger_pages_and_windows(server):
    err, out = call(server, "get_cash_ledger", account_id=1)
    assert not err
    assert out["total"] == len(out["entries"]) >= 1
    e = out["entries"][0]
    assert {"id", "date", "currency", "amount", "kind", "trade_id", "note"} <= set(e)
    err, out2 = call(server, "get_cash_ledger", account_id=1, limit=1, offset=out["total"])
    assert out2["entries"] == [] and out2["total"] == out["total"]
    err, msg = call(server, "get_cash_ledger", account_id=99)
    assert err and "not found" in msg


def test_list_plans(server):
    err, out = call(server, "list_plans", account_id=1)
    assert not err
    [p] = out["plans"]
    assert p["ticker"] == "AAA" and p["max_value_cad"] == "1000"


def test_get_stock_defaults_to_60_sessions_and_caps_at_400(server):
    err, out = call(server, "get_stock", ticker_or_symbol_id="AAA")
    assert not err
    assert out["ticker"] == "AAA" and len(out["sessions"]) == 60
    last = out["sessions"][-1]
    assert last["date"] == "2026-11-20"
    assert {"rsi_14", "sma_20", "sma_50", "sma_200", "ema_20", "volatility_20",
            "avg_volume_20", "lowest_low_20", "highest_high_20",
            "days_since_low_20"} <= set(last["indicators"])
    assert last["indicators"]["rsi_14"] > 70  # a steady climb
    err, out = call(server, "get_stock", ticker_or_symbol_id=1, sessions=1000)
    assert len(out["sessions"]) == 300  # all stored bars; the cap is 400
    err, out = call(server, "get_stock", ticker_or_symbol_id="NOPE")
    assert err and "no stock" in out


def test_get_status(server):
    err, out = call(server, "get_status")
    assert not err
    assert out["running"] is False and "notifications" in out and "last_run" in out


@pytest.mark.parametrize("name,args", [("get_trades", {"account_id": 99}),
                                       ("get_value_history", {"account_id": 99}),
                                       ("list_plans", {"account_id": 99})])
def test_unknown_account_is_an_error(server, name, args):
    err, msg = call(server, name, **args)
    assert err and "not found" in msg
