from datetime import timedelta

from sqlalchemy import select

from invstr.accounts import set_account_strategies, update_account
from invstr.engine.signals import fundable_flags
from invstr.models import Order, Signal, Watchlist, WatchlistItem
from invstr.money import D
from invstr.paper.autotrade import auto_trade
from invstr.paper.orders import DuplicateOrder
from tests.paper.helpers import FRI, MON, bar, cash_entry, hold, load_bars, strategy, symbol


def _world(s, auto=True, cad="100000"):
    st = strategy(s, "S")
    st.definition = {**st.definition, "stop_pct": 5}
    set_account_strategies(s, 1, [st.id])
    update_account(s, 1, auto_trade=auto, watchlists_all=True)
    cash_entry(s, "CAD", cad, kind="DEPOSIT")
    return st


def _stock(s, ticker, price=50, currency="CAD", listed=True):
    """A stock with a bar on FRI, on the "Mine" watchlist unless `listed` is false."""
    sym = symbol(s, ticker, currency)
    load_bars(s, sym, [bar(FRI, price)])
    if listed:
        wl = s.scalar(select(Watchlist).where(Watchlist.name == "Mine"))
        if wl is None:
            wl = Watchlist(name="Mine")
            s.add(wl)
            s.flush()
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
        s.flush()
    return sym


def _sig(s, st, sym, side="BUY", rank=0.3, position_id=None):
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side=side,
                 close=D("50"), indicator_value=25.0, rank_score=rank, position_id=position_id)
    s.add(sig)
    s.flush()
    return sig


def _orders(s):
    return list(s.scalars(select(Order).order_by(Order.id)))


def test_buys_strongest_first_while_cash_lasts(s):
    st = _world(s, cad="11500")
    held = _stock(s, "HHH")
    hold(s, held, 200, "50", strategy_id=st.id)  # 1500 cash left; a buy is 10% of 11500
    a, b = _stock(s, "AAA"), _stock(s, "BBB")
    _sig(s, st, a, rank=0.2)
    sb = _sig(s, st, b, rank=0.9)
    notes = auto_trade(s, FRI, account_id=1)
    orders = _orders(s)
    assert notes == [] and len(orders) == 1
    assert orders[0].symbol_id == b.id and orders[0].signal_id == sb.id
    assert all(o.side == "BUY" and o.order_type == "MARKET" and o.tif == "DAY" for o in orders)
    o = orders[0]
    assert o.strategy_id == st.id and o.stop_mode == "PCT" and o.stop_value == D("5")
    assert o.fill_on == MON


def test_sells_an_owned_position(s):
    st = _world(s)
    sym = _stock(s, "AAA")
    pos = hold(s, sym, 10, "50", strategy_id=st.id)
    _sig(s, st, sym, side="SELL", position_id=pos.id)
    assert auto_trade(s, FRI, account_id=1) == []
    (o,) = _orders(s)
    assert o.side == "SELL" and o.shares == D("10") and o.position_id == pos.id


def test_never_sells_imported_or_manual(s):
    st = _world(s)
    a, b = _stock(s, "AAA"), _stock(s, "BBB")
    imported = hold(s, a, 10, "50", strategy_id=st.id)
    imported.source = "IMPORT"
    manual = hold(s, b, 10, "50", strategy_id=None)
    _sig(s, st, a, side="SELL", position_id=imported.id)
    _sig(s, st, b, side="SELL", position_id=manual.id)
    auto_trade(s, FRI, account_id=1)
    assert _orders(s) == []


def test_auto_off_places_nothing(s):
    st = _world(s, auto=False)
    _sig(s, st, _stock(s, "AAA"))
    assert auto_trade(s, FRI, account_id=1) == []
    assert _orders(s) == []


def test_unfundable_signals_are_left(s):
    st = _world(s, cad="0")
    _sig(s, st, _stock(s, "AAA"))
    usd = _stock(s, "UUU", currency="USD")
    _sig(s, st, usd, rank=0.5)
    assert auto_trade(s, FRI, account_id=1) == []
    assert _orders(s) == []


def test_rerun_places_nothing_twice(s):
    st = _world(s)
    sym = _stock(s, "AAA")
    held = _stock(s, "BBB")
    pos = hold(s, held, 10, "50", strategy_id=st.id)
    _sig(s, st, sym)
    _sig(s, st, held, side="SELL", position_id=pos.id)
    auto_trade(s, FRI, account_id=1)
    assert len(_orders(s)) == 2
    assert auto_trade(s, FRI, account_id=1) == []
    assert len(_orders(s)) == 2


def test_refused_order_is_noted_and_others_go_on(s, monkeypatch):
    from invstr.paper import autotrade
    st = _world(s)
    a, b = _stock(s, "AAA"), _stock(s, "BBB")
    pos = hold(s, a, 10, "50", strategy_id=st.id)
    _sig(s, st, a, side="SELL", position_id=pos.id)
    _sig(s, st, b)
    real = autotrade.place_order

    def refuse_sells(s, req, **kw):
        if req.side == "SELL":
            raise DuplicateOrder("sell order 12 is already pending for this position")
        return real(s, req, **kw)

    monkeypatch.setattr(autotrade, "place_order", refuse_sells)
    notes = auto_trade(s, FRI, account_id=1)
    assert notes == ["auto (Paper account): skipped AAA sell: sell order 12 is already pending for this position"]
    assert [o.side for o in _orders(s)] == ["BUY"]


def test_older_buy_signal_is_not_bought(s):
    st = _world(s)
    sym = _stock(s, "AAA")
    old = _sig(s, st, sym)
    old.run_date = FRI - timedelta(days=7)
    s.flush()
    assert auto_trade(s, FRI, account_id=1) == []
    assert _orders(s) == []


def test_orders_are_rolled_back_with_the_caller(s):
    s.commit()  # nothing written in the open transaction
    st = _world(s)
    s.commit()
    _sig(s, st, _stock(s, "AAA"))
    s.commit()
    auto_trade(s, FRI, account_id=1)
    assert len(_orders(s)) == 1
    s.rollback()
    assert _orders(s) == []


def test_buys_only_the_accounts_stocks_and_still_sells_its_holdings(s):
    st = _world(s)
    listed, other = _stock(s, "AAA"), _stock(s, "OUT", listed=False)
    held = _stock(s, "HHH", listed=False)  # bought earlier, no longer one of its stocks
    pos = hold(s, held, 10, "50", strategy_id=st.id)
    _sig(s, st, listed, rank=0.2)
    _sig(s, st, other, rank=0.9)  # stronger, but not one of the account's stocks
    _sig(s, st, held, side="SELL", position_id=pos.id)
    assert auto_trade(s, FRI, account_id=1) == []
    assert [(o.side, o.symbol_id) for o in _orders(s)] == [("SELL", held.id), ("BUY", listed.id)]


def test_an_explicit_stock_set_replaces_the_accounts(s):
    st = _world(s)
    listed, other = _stock(s, "AAA"), _stock(s, "OUT", listed=False)
    _sig(s, st, listed)
    _sig(s, st, other)
    auto_trade(s, FRI, account_id=1, allowed={other.id})
    assert [o.symbol_id for o in _orders(s)] == [other.id]


def test_autotrade_places_short(s):
    st = _world(s)
    st.definition = {**st.definition, "direction": "SHORT"}
    update_account(s, 1, short_enabled=True)
    sym = _stock(s, "AAA")
    sig = _sig(s, st, sym, side="SHORT")
    [view] = fundable_flags(s, [sig], FRI, account_id=1)
    assert view.fundable and view.sizing.shares > 0
    assert auto_trade(s, FRI, account_id=1) == []
    (o,) = _orders(s)
    assert (o.side, o.status, o.order_type, o.tif) == ("SHORT", "PENDING", "MARKET", "DAY")
    assert o.shares == view.sizing.shares and o.signal_id == sig.id
    assert o.strategy_id == st.id and o.stop_value == D("5")


def test_autotrade_no_short_when_shorting_off(s):
    st = _world(s)
    st.definition = {**st.definition, "direction": "SHORT"}
    sig = _sig(s, st, _stock(s, "AAA"), side="SHORT")
    [view] = fundable_flags(s, [sig], FRI, account_id=1)
    assert not view.fundable and view.unfundable_reason == "shorting is off"
    auto_trade(s, FRI, account_id=1)
    assert _orders(s) == []
