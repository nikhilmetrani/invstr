from datetime import date

import pytest

from invstr.account_stocks import scan_stored, scan_symbols, stocks_for, watchlist_symbols
from invstr.accounts import create_account, update_account
from invstr.models import DayScan, Symbol, Watchlist, WatchlistItem

D = date(2026, 11, 23)


def _sym(s, ticker, currency="USD") -> int:
    sym = Symbol(ticker=ticker, currency=currency)
    s.add(sym)
    s.flush()
    return sym.id


def _list(s, name, symbol_ids) -> int:
    wl = Watchlist(name=name)
    s.add(wl)
    s.flush()
    for sid in symbol_ids:
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sid))
    s.flush()
    return wl.id


def _scan(s, day, market, symbol_ids):
    for rank, sid in enumerate(symbol_ids, 1):
        s.add(DayScan(date=day, market=market, symbol_id=sid, rank=rank, source="test"))
    s.flush()


@pytest.fixture
def world(s):
    us = [_sym(s, f"U{i}") for i in range(5)]
    ca = [_sym(s, f"C{i}", "CAD") for i in range(5)]
    tech = _list(s, "Tech", us[:2])
    banks = _list(s, "Banks", [us[1], ca[0]])
    _scan(s, D, "US", list(reversed(us)))  # ranks: U4, U3, U2, U1, U0
    _scan(s, D, "CA", ca)
    return {"us": us, "ca": ca, "tech": tech, "banks": banks}


def test_stocks_for_unions_watchlists_and_top_n_scan_picks_per_market(s, world):
    us, ca = world["us"], world["ca"]
    acc = create_account(s, "X")
    update_account(s, acc.id, watchlists_all=False, watchlist_ids=[world["tech"]], scan_on=True,
                   scan_markets=["US", "CA"], scan_top_n=2)
    assert watchlist_symbols(s, acc) == {us[0], us[1]}
    assert scan_symbols(s, acc, D) == {us[4], us[3], ca[0], ca[1]}
    assert stocks_for(s, acc, D) == {us[0], us[1], us[4], us[3], ca[0], ca[1]}
    update_account(s, acc.id, scan_markets=["CA"], scan_top_n=1)
    assert scan_symbols(s, acc, D) == {ca[0]}
    assert scan_symbols(s, acc, date(2026, 11, 24)) == set()  # nothing stored that day


def test_select_all_includes_a_watchlist_created_later(s, world):
    acc = create_account(s, "X")
    assert acc.watchlists_all is True
    later = _sym(s, "LATER")
    _list(s, "Later", [later])
    assert later in stocks_for(s, acc, D)
    assert stocks_for(s, acc, D) == {*world["us"][:2], world["ca"][0], later}


def test_scan_off_gives_no_picks(s, world):
    acc = create_account(s, "X")
    update_account(s, acc.id, watchlists_all=False, watchlist_ids=[], scan_on=False)
    assert scan_symbols(s, acc, D) == set()
    assert stocks_for(s, acc, D) == set()


def test_scan_stored(s, world):
    assert scan_stored(s, D, ["US"]) and scan_stored(s, D, ["CA", "US"])
    assert not scan_stored(s, date(2026, 11, 24), ["US", "CA"])
    _scan(s, date(2026, 11, 24), "CA", world["ca"][:1])
    assert scan_stored(s, date(2026, 11, 24), ["CA"])
    assert not scan_stored(s, date(2026, 11, 24), ["US"])


def test_new_accounts_get_defaults_by_kind(s):
    inv = create_account(s, "Inv")
    day = create_account(s, "Day", kind="DAY")
    assert (inv.watchlists_all, inv.watchlist_ids, inv.scan_on) == (True, [], False)
    assert (inv.scan_markets, inv.scan_top_n) == (["US", "CA"], 10)
    assert (day.watchlists_all, day.watchlist_ids, day.scan_on) == (False, [], True)
    assert (day.scan_markets, day.scan_top_n) == (["US"], 10)


@pytest.mark.parametrize("changes", [
    {"watchlist_ids": [999]}, {"scan_on": True, "scan_markets": []},
    {"scan_markets": ["EU"]}, {"scan_top_n": 0}, {"scan_top_n": 51}, {"scan_top_n": True},
    {"watchlists_all": "yes"}, {"scan_on": 1},
])
def test_update_account_rejects_bad_stock_settings(s, world, changes):
    acc = create_account(s, "X")
    with pytest.raises(ValueError):
        update_account(s, acc.id, **changes)


def test_update_account_dedupes_lists_and_turning_scan_on_needs_markets(s, world):
    acc = create_account(s, "X")
    update_account(s, acc.id, watchlist_ids=[world["banks"], world["tech"], world["banks"]])
    assert acc.watchlist_ids == [world["banks"], world["tech"]]
    update_account(s, acc.id, scan_on=False, scan_markets=[])  # allowed while off
    with pytest.raises(ValueError):
        update_account(s, acc.id, scan_on=True)


def test_scan_stored_ignores_losers_only(s, world):
    day = date(2026, 11, 25)
    s.add(DayScan(date=day, market="US", symbol_id=world["us"][0], rank=1, source="test",
                  side="DOWN"))
    s.flush()
    assert not scan_stored(s, day, ["US"])
    _scan(s, day, "US", world["us"][:1])
    assert scan_stored(s, day, ["US"])
