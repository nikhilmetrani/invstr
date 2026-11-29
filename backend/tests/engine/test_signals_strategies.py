from datetime import date, datetime

import pytest

from invstr.account_stocks import stocks_for
from invstr.accounts import update_account
from invstr.calendar import TORONTO
from invstr.engine.signals import (
    NO_ROOM,
    fundable_flags,
    generate_signals,
    sell_checks,
    strategy_stop_pct,
    suggest,
    visible_signals,
)
from invstr.models import (
    Account,
    AccountStrategy,
    DayScan,
    Order,
    Signal,
    Watchlist,
    WatchlistItem,
)
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.paper.orders import OrderRequest, place_order
from invstr.strategies import update_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.fakes import make_bars
from tests.paper.helpers import hold, load_bars, short, strategy, symbol

START = date(2026, 9, 1)
FALL = [100 - i for i in range(40)]
RISE = [50 + i for i in range(40)]


@pytest.fixture(autouse=True)
def account_one(s):
    s.add(Account(id=1, name="Paper account", watchlists_all=True))
    s.flush()


def mk(s, name, *, stop=None, active=True, archived=False):
    st = strategy(s, name)
    st.definition = {**SEED_RSI_DEF, **({"stop_pct": stop} if stop else {})}
    st.active, st.archived = active, archived
    s.flush()
    assign(s, st)  # unassigned strategies generate no buys
    return st


def stock(s, ticker, closes, wl):
    sym = symbol(s, ticker)
    s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    bars = make_bars(START, closes)
    load_bars(s, sym, bars)
    s.flush()
    return sym, bars[-1].date


def wlist(s, name):
    wl = Watchlist(name=name)
    s.add(wl)
    s.flush()
    return wl


def assign(s, st):
    s.merge(AccountStrategy(account_id=1, strategy_id=st.id))
    s.flush()


@pytest.mark.parametrize("archived", [False, True])
def test_inactive_strategy_only_sells_what_it_owns(s, archived):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", RISE, w)
    st = mk(s, "off", active=False, archived=archived)
    assign(s, st)
    deposit(s, D("10000"), d, account_id=1)
    owned = hold(s, sym, 5, "60", strategy_id=st.id)
    imp = hold(s, sym, 5, "60")
    imp.source = "IMPORT"
    s.flush()
    sigs = generate_signals(s, d, late=False)
    assert [(g.side, g.position_id) for g in sigs] == [("SELL", owned.id)]
    assert visible_signals(s, account_id=1, today=d) == sigs


def test_inactive_strategy_no_buy(s):
    w = wlist(s, "w")
    _, d = stock(s, "AAA", FALL, w)
    mk(s, "off", active=False)
    assert generate_signals(s, d, late=False) == []


def test_fundable_accumulates_exposure_per_symbol(s):
    w = wlist(s, "w")
    _, d = stock(s, "AAA", FALL, w)
    mk(s, "one", stop=10)
    mk(s, "two", stop=10)
    deposit(s, D("100000"), d, account_id=1)
    acct = s.get(Account, 1)
    acct.risk_pct, acct.concentration_pct = D("0.8"), D("10")
    s.flush()
    sigs = generate_signals(s, d, late=False)
    assert len(sigs) == 2
    alone = fundable_flags(s, sigs[:1], d, account_id=1)[0]
    exposure = alone.sizing.shares * sigs[0].close
    assert exposure == pytest.approx(D("8000"), rel=D("0.01"))
    first, second = fundable_flags(s, sigs, d, account_id=1)
    assert first.fundable
    assert not second.fundable and second.unfundable_reason == NO_ROOM
    total = first.sizing.shares * first.signal.close + second.sizing.shares * second.signal.close
    assert total <= D("10000")


def test_fundable_sizes_down_to_remaining_cap(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", FALL, w)
    mk(s, "one", stop=10)
    mk(s, "two", stop=10)
    deposit(s, D("100000"), d, account_id=1)
    acct = s.get(Account, 1)
    acct.risk_pct, acct.concentration_pct = D("5"), D("10")
    s.flush()
    # An existing holding with a stop at cost carries no planned loss; it uses 4% of the cap.
    h = hold(s, sym, 60, "61", stop_pct="0.01")
    h.stop_price = h.avg_cost
    deposit(s, D("3660"), d, account_id=1)
    s.flush()
    sigs = generate_signals(s, d, late=False)
    first, second = fundable_flags(s, sigs, d, account_id=1)
    cap = D("0.10") * D("103660")
    assert first.sizing.shares > 0 and second.sizing.shares < first.sizing.shares
    used = (60 + first.sizing.shares + second.sizing.shares) * D("61")
    assert used <= cap


def test_fundable_uses_strategy_stop(s):
    w = wlist(s, "w")
    _, d = stock(s, "AAA", FALL, w)
    mk(s, "five", stop=5)
    deposit(s, D("100000"), d, account_id=1)
    acct = s.get(Account, 1)
    acct.concentration_pct, acct.stop_pct = D("100"), D("10")
    s.flush()
    [sig] = generate_signals(s, d, late=False)
    [v] = fundable_flags(s, [sig], d, account_id=1)
    acct_sized = suggest(s, account_id=1, symbol_id=sig.symbol_id, price=sig.close,
                         stop_price=None, today=d)
    assert v.sizing.shares in (acct_sized.shares * 2, acct_sized.shares * 2 + 1)  # whole shares
    assert strategy_stop_pct(s, sig.strategy_id) == D("5")


def test_suggest_stop_pct_override(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", FALL, w)
    deposit(s, D("100000"), d, account_id=1)
    s.get(Account, 1).concentration_pct = D("100")
    s.flush()
    base = suggest(s, account_id=1, symbol_id=sym.id, price=D("61"), stop_price=None, today=d)
    five = suggest(s, account_id=1, symbol_id=sym.id, price=D("61"), stop_price=None, today=d,
                   stop_pct=D("5"))
    assert five.shares in (base.shares * 2, base.shares * 2 + 1)  # whole shares


def test_place_order_from_signal_defaults_to_strategy_stop(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", FALL, w)
    st = mk(s, "five", stop=5)
    assign(s, st)
    deposit(s, D("100000"), d, account_id=1)
    [sig] = generate_signals(s, d, late=False)
    now = datetime(2026, 10, 30, 12, tzinfo=TORONTO)
    o = place_order(s, OrderRequest(side="BUY", symbol_id=sym.id, shares=D("1"),
                                    signal_id=sig.id), account_id=1, now=now)
    assert o.stop_mode == "PCT" and o.stop_value == 5
    manual = place_order(s, OrderRequest(side="BUY", symbol_id=sym.id, shares=D("1")),
                         account_id=1, now=now)
    assert manual.stop_value == s.get(Account, 1).stop_pct
    assert isinstance(sig, Signal)


def test_unassigned_strategy_generates_no_buys(s):
    wl = wlist(s, "W")
    st = strategy(s, "nobody uses me")  # not assigned to any account
    _, d = stock(s, "AAA", [100 - i for i in range(40)], wl)
    assert [x for x in generate_signals(s, d, late=False) if x.strategy_id == st.id] == []


def test_buy_candidates_are_the_union_of_the_assigned_accounts_stocks(s):
    a_list, b_list, unused = wlist(s, "A"), wlist(s, "B"), wlist(s, "Unused")
    a_sym, d = stock(s, "AAA", FALL, a_list)
    b_sym, _ = stock(s, "BBB", FALL, b_list)
    stock(s, "UUU", FALL, unused)  # on no assigned account's lists
    pick = symbol(s, "PIK")  # a morning scan pick of the second account, on no watchlist
    load_bars(s, pick, make_bars(START, FALL))
    s.add(DayScan(date=d, market="CA", symbol_id=pick.id, rank=1, source="ibkr"))
    s.add(Account(id=2, name="Second"))
    replay = Account(id=3, name="Replay", kind="REPLAY", watchlists_all=True)
    s.add(replay)
    s.flush()
    update_account(s, 1, watchlists_all=False, watchlist_ids=[a_list.id])
    update_account(s, 2, watchlist_ids=[b_list.id], scan_on=True, scan_markets=["CA"])
    st = mk(s, "both")
    s.add(AccountStrategy(account_id=2, strategy_id=st.id))
    s.add(AccountStrategy(account_id=3, strategy_id=st.id))  # a replay's isn't live use
    s.flush()
    assert stocks_for(s, s.get(Account, 2), d) == {b_sym.id, pick.id}
    buys = {g.symbol_id for g in generate_signals(s, d, late=False) if g.side == "BUY"}
    assert buys == {a_sym.id, b_sym.id, pick.id}


def _sma3(op):
    return {"left": {"kind": "indicator", "indicator": "close"}, "op": op,
            "right": {"kind": "indicator", "indicator": "sma", "params": {"period": 3}}}


SHORT_DEF = {"direction": "SHORT", "buy_all": [_sma3("below")], "sell_any": [_sma3("above")],
             "stop_pct": 10}


def mk_short(s, name="shorty"):
    st = strategy(s, name)
    st.definition = dict(SHORT_DEF)
    s.flush()
    assign(s, st)
    return st


def test_short_strategy_emits_short_and_cover(s):
    w = wlist(s, "w")
    falling, d = stock(s, "AAA", FALL, w)
    rising, _ = stock(s, "BBB", RISE, w)
    st = mk_short(s)
    pos = short(s, rising, "10", "80", "400")
    pos.strategy_id = st.id
    s.flush()
    sigs = generate_signals(s, d, late=False)
    assert sorted((g.side, g.symbol_id, g.position_id) for g in sigs) == [
        ("COVER", rising.id, pos.id), ("SHORT", falling.id, None)]


def test_short_signal_hidden_when_long_held(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", FALL, w)
    other, _ = stock(s, "BBB", FALL, w)
    mk_short(s)
    mk(s, "long")
    deposit(s, D("100000"), d, account_id=1)
    hold(s, sym, 5, "61")  # a manual long in AAA
    short(s, other, "5", "61", "150")  # a manual short in BBB
    sigs = generate_signals(s, d, late=False)
    assert {(g.side, g.symbol_id) for g in sigs} == {
        ("SHORT", sym.id), ("SHORT", other.id), ("BUY", sym.id), ("BUY", other.id)}
    shown = {(g.side, g.symbol_id) for g in visible_signals(s, account_id=1, today=d)}
    assert shown == {("SHORT", other.id), ("BUY", sym.id)}


def test_direction_flip_same_day_reuses_the_signal(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", FALL, w)
    st = strategy(s, "flip")
    st.definition = {**SHORT_DEF, "direction": "LONG"}
    s.flush()
    assign(s, st)
    [buy] = generate_signals(s, d, late=False)
    assert buy.side == "BUY"
    update_strategy(s, st.id, definition=SHORT_DEF)
    [again] = generate_signals(s, d, late=False)  # a rerun of the same day
    assert again.id == buy.id and again.side == "SHORT" and again.symbol_id == sym.id
    assert s.query(Signal).count() == 1


def test_sell_check_pending_cover(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", RISE, w)
    st = mk_short(s)
    pos = short(s, sym, "10", "80", "400")
    pos.strategy_id = st.id
    s.add(Order(account_id=1, symbol_id=sym.id, side="COVER", shares=D("10"),
                status="PENDING", position_id=pos.id, fill_on=d))
    s.flush()
    assert sell_checks(s, 1, d)[pos.id] == [{"kind": "pending"}]


def test_sell_check_imported_holding_only_long_strategies(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", RISE, w)
    mk_short(s)
    long_st = mk(s, "long")
    pos = hold(s, sym, 5, "60")
    pos.source = "IMPORT"
    s.flush()
    assert [i["strategy"] for i in sell_checks(s, 1, d)[pos.id]] == [long_st.name]
