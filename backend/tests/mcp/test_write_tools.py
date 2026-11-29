from datetime import timedelta

import pytest
from sqlalchemy import func, select

from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.engine.daily_run import RUN_LOCK
from invstr.mcp import confirm
from invstr.mcp.server import build_mcp
from invstr.models import (
    Account,
    AccountStrategy,
    Bar,
    ClaudeAction,
    HoldingPlan,
    Order,
    PlanEvent,
    Position,
    Strategy,
    Symbol,
    Watchlist,
    WatchlistItem,
)
from tests.mcp.conftest import call, tool_names
from tests.paper.helpers import FRI

LINKED = "This account is linked to Wealthsimple; the next import replaces its holdings and cash."
BUSY = "invstr is busy (a daily run or price fetch is in progress); try again shortly"
WRITE_TOOLS = {"place_paper_order", "cancel_paper_order", "create_strategy", "update_strategy",
               "duplicate_strategy", "set_strategy_active", "archive_strategy",
               "start_strategy_test", "start_replay", "save_plan", "add_to_watchlist", "remove_from_watchlist",
               "save_research", "create_watchlist", "delete_watchlist", "delete_research_note"}
BUY = {"account_id": 1, "ticker_or_symbol_id": "AAA", "side": "BUY", "shares": "5",
       "reason": "RSI is low and the trend is up"}
NEW_DEF = {"buy_all": [{"left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
           "op": "below", "right": {"kind": "number", "value": 25}}],
           "sell_any": [{"left": {"kind": "indicator", "indicator": "rsi",
           "params": {"period": 14}},
           "op": "above", "right": {"kind": "number", "value": 75}}],
           "stop_pct": 8}


@pytest.fixture
def wserver(app):
    return build_mcp(app.state, "write")


def count(app, model, *where) -> int:
    with app.state.session_factory() as s:
        return s.scalar(select(func.count()).select_from(model).where(*where))


def preview(server, tool, **args):
    err, out = call(server, tool, **args)
    assert not err, out
    assert out["preview"] is True and out["token"]
    return out


def confirm_call(server, tool, p, **args):
    return call(server, tool, token=p["token"], summary=p["summary"], **args)


# --- registration -----------------------------------------------------------------------------


def test_write_mode_lists_the_write_tools_and_read_mode_does_not(app, wserver):
    names = tool_names(wserver)
    assert WRITE_TOOLS <= names
    assert "get_account" in names
    read = build_mcp(app.state, "read")
    assert not WRITE_TOOLS & tool_names(read)
    err, _ = call(read, "place_paper_order", **BUY)
    assert err


def test_no_delete_tools(wserver):
    """Claude may delete a watchlist or a research note, nothing else."""
    allowed = {"delete_watchlist", "delete_research_note"}
    assert not any(w in n for n in tool_names(wserver) - allowed
                   for w in ("delete", "remove_plan", "remove_strategy", "remove_account"))


# --- the preview / confirm contract (through place_paper_order) -------------------------------


def test_order_preview_writes_nothing_and_returns_a_token(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    assert p["summary"] == ("Buy 5 AAA in Paper account at market, next open (2026-11-24); "
                            "est. C$249.50; stop 10% (C$44.91).")
    assert p["details"]["total_cad"] == "249.50"
    assert p["warnings"] == []
    assert count(app, Order) == 1  # the fixture's pending order only


def test_confirm_applies_with_attribution(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    err, out = confirm_call(wserver, "place_paper_order", p, **BUY)
    assert not err, out
    assert out["applied"] is True and out["summary"] == p["summary"]
    with app.state.session_factory() as s:
        o = s.get(Order, out["order_id"])
        assert (o.created_by, o.reason, o.status) == ("claude", BUY["reason"], "PENDING")
        assert str(o.shares) == "5"


def test_token_reuse_is_refused(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    assert not confirm_call(wserver, "place_paper_order", p, **BUY)[0]
    err, msg = confirm_call(wserver, "place_paper_order", p, **BUY)
    assert err and "preview again" in msg
    assert count(app, Order) == 2


def test_different_arguments_with_a_token_are_refused(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    err, msg = confirm_call(wserver, "place_paper_order", p, **{**BUY, "shares": "6"})
    assert err and "preview again" in msg
    err, msg = confirm_call(wserver, "cancel_paper_order", p, account_id=1, order_id=1,
                            reason="x")
    assert err
    assert count(app, Order) == 1


def test_summary_must_match_the_preview(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    err, msg = call(wserver, "place_paper_order", token=p["token"], summary="Buy 1 AAA", **BUY)
    assert err and "summary" in msg
    err, msg = call(wserver, "place_paper_order", token=p["token"], **BUY)
    assert err
    assert count(app, Order) == 1


def test_price_moved_gives_a_fresh_preview_and_writes_nothing(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    with app.state.session_factory() as s:
        sym = s.scalar(select(Symbol).where(Symbol.ticker == "AAA"))
        b = s.scalar(select(Bar).where(Bar.symbol_id == sym.id, Bar.date == FRI))
        b.close = b.adj_close = b.close + 10
        s.commit()
    err, out = confirm_call(wserver, "place_paper_order", p, **BUY)
    assert not err, out
    assert out["applied"] is False and out["changed"] is True
    assert out["summary"] != p["summary"] and "est. C$299.50" in out["summary"]
    assert out["token"] != p["token"]
    assert count(app, Order) == 1
    err, out = confirm_call(wserver, "place_paper_order", out, **BUY)
    assert not err and out["applied"] is True
    assert count(app, Order) == 2


def test_busy_while_a_run_holds_the_lock(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    assert RUN_LOCK.acquire()
    try:
        err, msg = call(wserver, "place_paper_order", **BUY)
        assert err and BUSY in msg
        err, msg = confirm_call(wserver, "place_paper_order", p, **BUY)
        assert err and BUSY in msg
    finally:
        RUN_LOCK.release()
    assert count(app, Order) == 1
    # the token was not used up by the refused confirm
    assert confirm_call(wserver, "place_paper_order", p, **BUY)[1]["applied"] is True


def test_linked_account_warning(app, wserver):
    with app.state.session_factory() as s:
        s.get(Account, 1).external_ref = "wealthsimple:abc"
        s.commit()
    p = preview(wserver, "place_paper_order", **BUY)
    assert LINKED in p["warnings"]
    assert LINKED in p["summary"]


def test_reason_is_required_and_short(wserver):
    err, msg = call(wserver, "place_paper_order", **{**BUY, "reason": "x" * 201})
    assert err and "200" in msg
    err, msg = call(wserver, "place_paper_order", **{**BUY, "reason": "  "})
    assert err and "reason" in msg
    args = {k: v for k, v in BUY.items() if k != "reason"}
    assert call(wserver, "place_paper_order", **args)[0]


def test_order_errors_show_in_the_preview(app, wserver):
    err, msg = call(wserver, "place_paper_order", **{**BUY, "side": "SELL"})
    assert err and "position_id" in msg
    err, msg = call(wserver, "place_paper_order", **{**BUY, "account_id": 99})
    assert err and "not found" in msg


def test_sell_and_limit_summary(app, wserver):
    with app.state.session_factory() as s:
        pos = s.scalar(select(Position))
    p = preview(wserver, "place_paper_order", account_id=1, ticker_or_symbol_id="AAA",
                side="SELL", shares="4", order_type="LIMIT", limit_price="55", tif="GTC",
                position_id=pos.id, reason="take profit")
    assert p["summary"] == ("Sell 4 AAA (of 10 held) in Paper account at limit C$55.00, good "
                            "till cancelled, from 2026-11-24; est. proceeds C$220.00.")


def test_mcp_place_short_two_step(app, wserver):
    from invstr.models import Account
    from tests.paper.helpers import bar as day_bar
    from tests.paper.helpers import load_bars, short, symbol
    with app.state.session_factory() as s:
        sym = symbol(s, "SHOP.TO")
        load_bars(s, sym, [day_bar(FRI, 152.30)])
        s.get(Account, 1).short_enabled = True
        s.commit()
    args = {"account_id": 1, "ticker_or_symbol_id": "SHOP.TO", "side": "SHORT", "shares": "40",
            "stop_pct": "10", "reason": "breaking down"}
    p = preview(wserver, "place_paper_order", **args)
    assert p["summary"].startswith("Short 40 SHOP.TO in Paper account at market, next open")
    assert "proceeds C$6,092.00" in p["summary"] and "stop 10% (C$167.53)" in p["summary"]
    assert p["details"]["short"]["margin"] == "3046.00"
    err, out = confirm_call(wserver, "place_paper_order", p, **args)
    assert not err, out
    with app.state.session_factory() as s:
        o = s.get(Order, out["order_id"])
        assert (o.side, o.created_by, o.status) == ("SHORT", "claude", "PENDING")
        pos = short(s, s.get(Symbol, sym.id), "40", "152.30", "9138.00", stop="167.53")
        s.commit()
        pos_id = pos.id
    err, msg = call(wserver, "place_paper_order", **{**args, "side": "COVER", "stop_pct": None})
    assert err and "position_id" in msg
    err, msg = call(wserver, "place_paper_order",
                    **{**args, "side": "COVER", "position_id": pos_id})
    assert err and "stop_pct" in msg
    cover = {**args, "side": "COVER", "stop_pct": None, "position_id": pos_id}
    p = preview(wserver, "place_paper_order", **cover)
    assert p["summary"].startswith("Cover 40 SHOP.TO (of 40 held) in Paper account at market")
    assert "profit if filled" in p["summary"]
    err, out = confirm_call(wserver, "place_paper_order", p, **cover)
    assert not err, out


def test_confirm_token_expires(monkeypatch):
    t = confirm.issue("tool", {"a": 1}, "S")
    assert confirm.take(t, "tool", {"a": 1}) == "S"
    assert confirm.take(t, "tool", {"a": 1}) is None
    t = confirm.issue("tool", {"a": 1}, "S")
    real = confirm._now
    monkeypatch.setattr(confirm, "_now", lambda: real() + timedelta(minutes=11).total_seconds())
    assert confirm.take(t, "tool", {"a": 1}) is None


# --- orders: cancel -------------------------------------------------------------------------


def test_cancel_paper_order(app, wserver):
    args = {"account_id": 1, "order_id": 1, "reason": "no longer wanted"}
    p = preview(wserver, "cancel_paper_order", **args)
    assert p["summary"] == "Cancel order 1 in Paper account: Buy 2 AAA at market, fills from 2026-11-23."
    with app.state.session_factory() as s:
        assert s.get(Order, 1).status == "PENDING"
    err, out = confirm_call(wserver, "cancel_paper_order", p, **args)
    assert not err and out["applied"] is True
    with app.state.session_factory() as s:
        assert s.get(Order, 1).status == "CANCELLED"


# --- strategies -------------------------------------------------------------------------------


def test_locked_strategy_rule_edit_refused_in_preview(app, wserver):
    with app.state.session_factory() as s:
        sid = s.scalar(select(Strategy.id).order_by(Strategy.id))
    err, msg = call(wserver, "update_strategy", strategy_id=sid, definition=NEW_DEF,
                    reason="tighter entry")
    assert err and "duplicate it" in msg
    # a rename is still allowed on a locked strategy
    p = preview(wserver, "update_strategy", strategy_id=sid, name="Renamed", reason="clearer")
    assert "rename to \"Renamed\"" in p["summary"]


def test_strategy_tools_ignore_watchlists(app, wserver):
    """Strategies have no watchlists; a stale `watchlist_ids` is dropped by the SDK (unknown
    arguments are ignored), so the change is the same as without it."""
    args = {"name": "Deep dips", "definition": NEW_DEF, "reason": "buy deeper dips"}
    assert (preview(wserver, "create_strategy", watchlist_ids=[99], **args)["summary"]
            == preview(wserver, "create_strategy", **args)["summary"])
    with app.state.session_factory() as s:
        sid = s.scalar(select(Strategy.id).order_by(Strategy.id))
    err, msg = call(wserver, "update_strategy", strategy_id=sid, watchlist_ids=[1],
                    reason="narrow")
    assert err and msg.endswith("nothing would change")


def test_create_strategy_attributed(app, wserver):
    args = {"name": "Deep dips", "definition": NEW_DEF, "reason": "buy deeper dips"}
    p = preview(wserver, "create_strategy", **args)
    assert p["summary"] == ('Create strategy "Deep dips": Buy when RSI 14 < 25 · Sell when '
                            'RSI 14 > 75 · Stop 8%; buys the stocks of the accounts it is assigned to · '
                            'rules editable (it has not traded).')
    assert count(app, Strategy, Strategy.name == "Deep dips") == 0
    err, out = confirm_call(wserver, "create_strategy", p, **args)
    assert not err and out["applied"]
    with app.state.session_factory() as s:
        st = s.get(Strategy, out["strategy_id"])
        assert (st.created_by, st.reason, st.active) == ("claude", "buy deeper dips", True)


def test_create_strategy_bad_definition_refused(wserver):
    err, msg = call(wserver, "create_strategy", name="Bad", definition={"buy_all": []},
                    reason="x")
    assert err and "invalid strategy definition" in msg


def test_duplicate_pause_archive_strategy(app, wserver):
    with app.state.session_factory() as s:
        src = s.scalar(select(Strategy).order_by(Strategy.id))
        sid, name = src.id, src.name
    args = {"strategy_id": sid, "reason": "try a variant"}
    p = preview(wserver, "duplicate_strategy", **args)
    assert p["summary"].startswith(f'Duplicate strategy "{name}" as "{name} (copy)": Buy when ')
    out = confirm_call(wserver, "duplicate_strategy", p, **args)[1]
    new_id = out["strategy_id"]
    with app.state.session_factory() as s:
        assert s.get(Strategy, new_id).created_by == "claude"

    args = {"strategy_id": new_id, "active": False, "reason": "pause it"}
    p = preview(wserver, "set_strategy_active", **args)
    assert p["summary"] == (f'Pause strategy "{name} (copy)" · '
                           "rules editable (it has not traded).")
    confirm_call(wserver, "set_strategy_active", p, **args)
    args = {"strategy_id": new_id, "reason": "not needed"}
    p = preview(wserver, "archive_strategy", **args)
    assert p["summary"] == (f'Archive strategy "{name} (copy)" · '
                           "rules editable (it has not traded).")
    confirm_call(wserver, "archive_strategy", p, **args)
    with app.state.session_factory() as s:
        st = s.get(Strategy, new_id)
        assert (st.active, st.archived) == (False, True)


def test_start_strategy_test(app, wserver):
    with app.state.session_factory() as s:
        st = s.scalar(select(Strategy).order_by(Strategy.id))
        sid, name = st.id, st.name
    args = {"strategy_id": sid, "starting_cash_cad": "25000", "reason": "measure it"}
    p = preview(wserver, "start_strategy_test", **args)
    assert p["summary"] == (f'Start a test of strategy "{name}": new paper account "{name}" '
                            "with C$25,000.00, auto trading on · rules locked (it has traded).")
    assert count(app, Account) == 1
    out = confirm_call(wserver, "start_strategy_test", p, **args)[1]
    assert out["applied"]
    with app.state.session_factory() as s:
        acc = s.get(Account, out["account_id"])
        assert acc.auto_trade and acc.platform == "Paper test"
        assert s.scalar(select(AccountStrategy.strategy_id).where(
            AccountStrategy.account_id == acc.id)) == sid


# --- plans -------------------------------------------------------------------------------------


def test_save_plan_lists_changes_and_moves_stops(app, wserver):
    body = {"max_value_cad": "1500", "exit_price": "40",
            "exits": [{"text": "Guidance cut"}],
            "steps": [{"amount_kind": "SHARES", "amount": "2",
            "trigger": {"kind": "PRICE", "op": "below", "value": "45"}}],
            "reviews": [{"on": "2027-01-15", "note": "After results"}]}
    args = {"account_id": 1, "ticker_or_symbol_id": "AAA", "body": body, "reason": "protect the gain"}
    p = preview(wserver, "save_plan", **args)
    assert p["summary"] == (
        "Edit the AAA plan in Paper account: cap C$1,000.00 → C$1,500.00; exit price none → "
        "C$40.00 (moves the stop of 1 holding, 10 shares, to C$40.00); exit added: "
        "\"Guidance cut\"; step added: 2 shares when price below C$45.00; review added: "
        "2027-01-15 \"After results\".")
    with app.state.session_factory() as s:
        assert str(s.scalar(select(Position)).stop_price) == "36.0000"
    err, out = confirm_call(wserver, "save_plan", p, **args)
    assert not err and out["applied"], out
    with app.state.session_factory() as s:
        assert str(s.scalar(select(Position)).stop_price) == "40.0000"
        ev = s.scalars(select(PlanEvent).where(PlanEvent.kind == "CLAUDE")).all()
        assert [e.text for e in ev] == ["protect the gain"]


def test_save_plan_from_template_creates_a_plan(app, wserver):
    with app.state.session_factory() as s:
        s.query(HoldingPlan).delete()
        s.commit()
    args = {"account_id": 1, "ticker_or_symbol_id": "AAA", "template_key": "hold", "reason": "plan it"}
    p = preview(wserver, "save_plan", **args)
    assert p["summary"].startswith("Create a plan for AAA in Paper account: cap none → C$")
    assert count(app, HoldingPlan) == 0
    out = confirm_call(wserver, "save_plan", p, **args)[1]
    assert out["applied"] and out["plan_id"]
    assert count(app, PlanEvent, PlanEvent.kind == "CLAUDE") == 1


def test_save_plan_needs_body_or_template(wserver):
    err, msg = call(wserver, "save_plan", account_id=1, ticker_or_symbol_id="AAA", reason="x")
    assert err and "template_key" in msg
    err, msg = call(wserver, "save_plan", account_id=1, ticker_or_symbol_id="AAA",
                    template_key="nope", reason="x")
    assert err and "hold" in msg


# --- watchlists --------------------------------------------------------------------------------


def fake_search(app, *refs, raises=None):
    def search(q):
        if raises:
            raise raises
        return list(refs)

    app.state.symbol_search = search


def main_id(app) -> int:
    with app.state.session_factory() as s:
        return s.scalar(select(Watchlist.id).where(Watchlist.name == "Main"))


def test_add_and_remove_watchlist_stock(app, wserver):
    fake_search(app, SymbolRef("BBB", "USD", "NASDAQ", 111), SymbolRef("BBB", "CAD", "TSE", 222),
                SymbolRef("BBBX", "USD", "NYSE", 333))
    wid = main_id(app)
    with app.state.session_factory() as s:  # start from an empty Main
        s.execute(WatchlistItem.__table__.delete().where(WatchlistItem.watchlist_id == wid))
        s.commit()
    args = {"watchlist_id": wid, "stocks": [{"ticker": "bbb", "currency": "USD"}],
            "reason": "worth watching"}
    p = preview(wserver, "add_to_watchlist", **args)
    assert p["summary"] == ('Add 1 stock to watchlist "Main": BBB (NASDAQ, USD); '
                            "prices will be fetched for BBB.")
    assert count(app, Symbol, Symbol.ticker == "BBB") == 0
    out = confirm_call(wserver, "add_to_watchlist", p, **args)[1]
    assert out["applied"]
    app.state.backfill_thread.join(5)
    assert count(app, WatchlistItem, WatchlistItem.watchlist_id == wid) == 1
    with app.state.session_factory() as s:
        bbb = s.scalars(select(Symbol).where(Symbol.ticker == "BBB")).one()
        assert (bbb.exchange, bbb.con_id, bbb.currency) == ("NASDAQ", 111, "USD")

    args = {"watchlist_id": wid, "ticker_or_symbol_id": "BBB", "reason": "lost interest"}
    p = preview(wserver, "remove_from_watchlist", **args)
    assert p["summary"] == 'Remove BBB (USD) from watchlist "Main".'
    assert confirm_call(wserver, "remove_from_watchlist", p, **args)[1]["applied"]
    assert count(app, WatchlistItem, WatchlistItem.watchlist_id == wid) == 0


def test_add_many_skips_what_it_cannot_add(app, wserver):
    """Known stocks skip the search; unknown, ambiguous and duplicate ones are warnings."""
    wid = main_id(app)
    with app.state.session_factory() as s:
        s.execute(WatchlistItem.__table__.delete().where(WatchlistItem.watchlist_id == wid))
        s.commit()
    fake_search(app, SymbolRef("CCC", "USD", "NYSE", 7))
    stocks = [{"ticker": "AAA", "currency": "CAD"}, {"ticker": "CCC", "currency": "USD"},
              {"ticker": "CCC", "currency": "usd"}, {"ticker": "ZZZ", "currency": "USD"},
              {"ticker": "QQQ", "currency": "EUR"}]
    args = {"watchlist_id": wid, "stocks": stocks, "reason": "a few ideas"}
    p = preview(wserver, "add_to_watchlist", **args)
    assert p["summary"].startswith('Add 2 stocks to watchlist "Main": AAA (')
    assert "CCC (NYSE, USD); prices will be fetched for CCC." in p["summary"]
    assert len(p["warnings"]) == 2
    assert p["warnings"][0].startswith("ZZZ USD: no listing of ZZZ in USD")
    assert p["warnings"][1].startswith("QQQ EUR: not a valid ticker and currency")
    assert confirm_call(wserver, "add_to_watchlist", p, **args)[1]["applied"]
    app.state.backfill_thread.join(5)
    assert count(app, WatchlistItem, WatchlistItem.watchlist_id == wid) == 2

    err, msg = call(wserver, "add_to_watchlist", watchlist_id=wid,
                    stocks=[{"ticker": "AAA", "currency": "CAD"}], reason="again")
    assert err and "nothing to add: AAA CAD: already on this watchlist" in msg
    err, msg = call(wserver, "add_to_watchlist", watchlist_id=wid, stocks=[], reason="x")
    assert err and "1 to 50" in msg


def test_create_and_delete_watchlist(app, wserver):
    args = {"name": " Ideas ", "reason": "a place for new ideas"}
    p = preview(wserver, "create_watchlist", **args)
    assert p["summary"].startswith('Create watchlist "Ideas"')
    assert count(app, Watchlist, Watchlist.name == "Ideas") == 0
    out = confirm_call(wserver, "create_watchlist", p, **args)[1]
    assert out["applied"]
    wid = out["watchlist_id"]
    err, msg = call(wserver, "create_watchlist", name="Ideas", reason="again")
    assert err and "already exists" in msg

    with app.state.session_factory() as s:
        acc = s.get(Account, 1)
        acc.watchlists_all, acc.watchlist_ids, acc.scan_on = False, [wid], False
        aname = acc.name
        s.commit()
    args = {"watchlist_id": wid, "reason": "not useful"}
    p = preview(wserver, "delete_watchlist", **args)
    assert p["summary"].startswith(f'Delete watchlist "Ideas" (0 stocks); accounts that chose it: {aname}.')
    assert p["warnings"] == [f'"{aname}" chose only this watchlist, so its strategies will buy nothing']
    assert confirm_call(wserver, "delete_watchlist", p, **args)[1]["applied"]
    assert count(app, Watchlist, Watchlist.id == wid) == 0
    with app.state.session_factory() as s:
        assert s.get(Account, 1).watchlist_ids == []
    err, msg = call(wserver, "delete_watchlist", **args)
    assert err and "not found" in msg


# --- the actions log and the lock state -------------------------------------------------------


def test_confirmed_write_logs_one_action_and_a_preview_none(app, wserver):
    p = preview(wserver, "create_strategy", name="Dip", definition=NEW_DEF, reason="because")
    assert count(app, ClaudeAction) == 0
    err, out = confirm_call(wserver, "create_strategy", p, name="Dip", definition=NEW_DEF,
                            reason="because")
    assert not err and out["applied"] is True
    with app.state.session_factory() as s:
        rows = list(s.scalars(select(ClaudeAction)))
    assert len(rows) == 1
    a = rows[0]
    assert (a.tool, a.reason, a.strategy_id) == ("create_strategy", "because", out["strategy_id"])
    assert a.summary == p["summary"]


def test_a_refused_confirm_logs_nothing(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    err, _ = call(wserver, "place_paper_order", token=p["token"], summary="other", **BUY)
    assert err
    assert count(app, ClaudeAction) == 0


def test_order_action_records_the_account_and_plan_save_the_plan(app, wserver):
    p = preview(wserver, "place_paper_order", **BUY)
    confirm_call(wserver, "place_paper_order", p, **BUY)
    with app.state.session_factory() as s:
        a = s.scalar(select(ClaudeAction))
    assert (a.tool, a.account_id) == ("place_paper_order", 1)


def test_strategy_summaries_say_whether_the_rules_are_locked(app, wserver):
    p = preview(wserver, "set_strategy_active", strategy_id=1, active=False, reason="r")
    assert "rules locked (it has traded)" in p["summary"]
    p = preview(wserver, "create_strategy", name="Fresh", definition=NEW_DEF, reason="r")
    assert "rules editable (it has not traded)" in p["summary"]


def test_reason_is_stripped_once_everywhere(app, wserver):
    args = {**BUY, "reason": "  padded reason \n"}
    p = preview(wserver, "place_paper_order", **args)
    assert confirm_call(wserver, "place_paper_order", p, **args)[1]["applied"] is True
    with app.state.session_factory() as s:
        order = s.scalars(select(Order).where(Order.created_by == "claude")).one()
        action = s.scalars(select(ClaudeAction)).one()
    assert order.reason == action.reason == "padded reason"
    sargs = {"name": "Padded", "definition": NEW_DEF, "reason": " why \n"}
    p = preview(wserver, "create_strategy", **sargs)
    assert confirm_call(wserver, "create_strategy", p, **sargs)[1]["applied"] is True
    with app.state.session_factory() as s:
        st = s.scalars(select(Strategy).where(Strategy.name == "Padded")).one()
        acts = list(s.scalars(select(ClaudeAction).order_by(ClaudeAction.id)))
    assert st.reason == acts[-1].reason == "why"


def test_tools_carry_read_only_and_destructive_hints(wserver):
    import asyncio

    from mcp.client import Client

    async def go():
        async with Client(wserver) as c:
            return (await c.list_tools()).tools

    tools = {t.name: t.annotations for t in asyncio.run(go())}
    for name in WRITE_TOOLS:
        assert (tools[name].read_only_hint, tools[name].destructive_hint) == (False, True), name
    for name in set(tools) - WRITE_TOOLS:
        assert tools[name].read_only_hint is True, name


def test_add_to_watchlist_refuses_unresolvable_tickers(app, wserver):
    with app.state.session_factory() as s:
        wid = s.scalar(select(Watchlist.id).where(Watchlist.name == "Main"))
    args = {"watchlist_id": wid, "stocks": [{"ticker": "ZZZ", "currency": "USD"}], "reason": "x"}

    fake_search(app)
    err, msg = call(wserver, "add_to_watchlist", **args)
    assert err and "finds nothing for ZZZ" in msg

    fake_search(app, SymbolRef("ZZZ", "CAD", "TSE", 1), SymbolRef("ZZZY", "USD", "NYSE", 2))
    err, msg = call(wserver, "add_to_watchlist", **args)
    assert err and "no listing of ZZZ in USD" in msg and "ZZZ on TSE in CAD" in msg

    fake_search(app, SymbolRef("ZZZ", "USD", "NYSE", 1), SymbolRef("ZZZ", "USD", "ARCA", 2))
    err, msg = call(wserver, "add_to_watchlist", **args)
    assert err and "several listings" in msg and "NYSE" in msg and "ARCA" in msg

    fake_search(app, raises=SourceUnavailable("down"))
    err, msg = call(wserver, "add_to_watchlist", **args)
    assert err and "unavailable" in msg
    assert count(app, Symbol, Symbol.ticker == "ZZZ") == 0


def test_duplicate_day_strategy_preview_describes_it(wserver, app):
    with app.state.session_factory() as s:
        sid = s.scalar(select(Strategy.id).where(Strategy.name == "ORB + VWAP"))
    p = preview(wserver, "duplicate_strategy", strategy_id=sid, reason="try a variant")
    assert "ORB + VWAP" in p["summary"] and "Stop at the opening range low" in p["summary"]
