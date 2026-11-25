from datetime import date, datetime
from fractions import Fraction

import pytest
from sqlalchemy import select

from invstr.accounts import set_account_strategies, update_account
from invstr.calendar import TORONTO
from invstr.fees import FxFee
from invstr.models import Account, CashEntry, Order, Position, Signal, SignalAction, Trade
from invstr.money import D, cash
from invstr.paper.cash import balances, deposit
from invstr.paper.orders import (
    NO_CASH,
    DuplicateOrder,
    OrderRequest,
    cancel_order,
    fill_orders_for,
    max_affordable_shares,
    place_order,
)
from invstr.paper.positions import apply_split, open_positions, sell_shares
from invstr.paper.stops import process_stops
from tests.paper.helpers import (
    FRI,
    MON,
    TUE,
    bar,
    cash_entry,
    fx_for,
    hold,
    load_bars,
    strategy,
    symbol,
)

SAT_NOON = datetime(2026, 11, 21, 12, 0, tzinfo=TORONTO)
WED, THU = date(2026, 11, 25), date(2026, 11, 26)
PCT_FEE = FxFee("PCT", D("1.5"))


def _evening(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time(), tzinfo=TORONTO).replace(hour=18)


def _account(s, id_: int, name: str = "") -> Account:
    acc = Account(id=id_, name=name or f"acc{id_}")
    s.add(acc)
    s.flush()
    return acc


def _place(s, side, sym, shares, *, account_id=1, now=SAT_NOON, **kw):
    req = OrderRequest(side=side, symbol_id=sym.id, shares=shares, **kw)
    return place_order(s, req, account_id=account_id, now=now)


def _buy(s, sym, shares, **kw):
    return _place(s, "BUY", sym, shares, **kw)


def _sell(s, pos, shares=None, **kw):
    from invstr.models import Symbol

    sym = s.get(Symbol, pos.symbol_id)
    return _place(s, "SELL", sym, pos.shares if shares is None else shares,
                  position_id=pos.id, **kw)


def _fill(s, d, account_id=1, rate="1.40"):
    return fill_orders_for(s, d, fx_for(d, rate), account_id=account_id)


def _flat(s, sym, price=50.0):
    load_bars(s, sym, [bar(FRI, price), bar(MON, price)])


def _signal(s, st, sym, side="BUY", rank=0.3, position_id=None):
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side=side,
                 close=D("50"), indicator_value=25.0, rank_score=rank, position_id=position_id)
    s.add(sig)
    s.flush()
    return sig


# --- market and limit fills ---------------------------------------------------------------


def test_market_buy_fills_typed_shares_at_open(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    order = _buy(s, sym, 7)
    assert (order.fill_on, order.account_id, order.stop_mode, order.stop_value) == (
        MON, 1, "PCT", D("10"))

    [r] = _fill(s, MON)

    assert (r.order_id, r.status, r.shares, r.price, r.note) == (
        order.id, "FILLED", 7, D("50.0000"), "")
    [pos] = open_positions(s, account_id=1)
    assert (pos.shares, pos.avg_cost, pos.stop_price, pos.source, pos.account_id) == (
        7, D("50.0000"), D("45.0000"), "APP", 1)
    [t] = s.scalars(select(Trade)).all()
    assert (t.side, t.shares, t.reason, t.fill_date) == ("BUY", 7, "MANUAL", MON)
    assert balances(s, account_id=1) == {"CAD": D("99650.00"), "USD": D("0.00")}


def test_buy_reduced_when_cash_short(s):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym, 50)

    [r] = _fill(s, MON)

    assert (r.status, r.shares, r.note) == ("FILLED", 20, "reduced from 50 shares: not enough cash")
    assert balances(s, account_id=1)["CAD"] == D("0.00")


def test_buy_rejected_when_no_cash(s):
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    order = _buy(s, sym, 5)
    [r] = _fill(s, MON)
    assert (r.status, r.shares, r.note) == ("REJECTED", 0, NO_CASH)
    assert (order.status, order.note) == ("REJECTED", NO_CASH)


def test_limit_buy_fills_at_min_open_limit(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 52.0, low=48.0)])
    _buy(s, sym, 10, order_type="LIMIT", limit_price=D("50"))
    [r] = _fill(s, MON)
    assert (r.status, r.shares, r.price) == ("FILLED", 10, D("50.0000"))


def test_limit_buy_gap_down_fills_at_open(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 47.0)])
    _buy(s, sym, 10, order_type="LIMIT", limit_price=D("50"))
    [r] = _fill(s, MON)
    assert (r.status, r.price) == ("FILLED", D("47.0000"))


def test_limit_sell_fills_at_max_open_limit(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 58.0, high=61.0)])
    pos = hold(s, sym, 100, "50")
    _sell(s, pos, order_type="LIMIT", limit_price=D("60"))
    [r] = _fill(s, MON)
    assert (r.status, r.shares, r.price) == ("FILLED", 100, D("60.0000"))
    assert pos.status == "CLOSED"


def test_limit_sell_gap_up_fills_at_open(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 63.0)])
    pos = hold(s, sym, 100, "50")
    _sell(s, pos, order_type="LIMIT", limit_price=D("60"))
    [r] = _fill(s, MON)
    assert (r.status, r.price) == ("FILLED", D("63.0000"))


def test_day_limit_expires_when_not_reached(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0, low=49.0)])
    order = _buy(s, sym, 10, order_type="LIMIT", limit_price=D("45"))
    [r] = _fill(s, MON)
    assert (r.status, r.shares, r.note) == ("EXPIRED", 0, "limit not reached")
    assert (order.status, order.note) == ("EXPIRED", "limit not reached")
    assert s.scalar(select(Trade)) is None


def test_gtc_limit_waits_then_fills(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0, low=49.0), bar(TUE, 46.0, low=44.0)])
    order = _buy(s, sym, 10, order_type="LIMIT", limit_price=D("45"), tif="GTC")

    assert _fill(s, MON) == []
    assert order.status == "PENDING"

    [r] = _fill(s, TUE)
    assert (r.status, r.shares, r.price) == ("FILLED", 10, D("45.0000"))


def test_day_limit_waits_when_bar_missing(s):  # Review Focus 5
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0)])
    order = _buy(s, sym, 10, order_type="LIMIT", limit_price=D("45"))
    assert order.fill_on == MON

    assert _fill(s, MON) == []  # data gap on the fill day
    assert order.status == "PENDING"

    load_bars(s, sym, [bar(FRI, 50.0), bar(TUE, 46.0, low=44.0)])
    [r] = _fill(s, TUE)
    assert (r.status, r.price) == ("FILLED", D("45.0000"))


def test_orders_untouched_before_fill_on(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    order = _buy(s, sym, 5)
    order.fill_on = TUE
    s.flush()
    assert _fill(s, MON) == []
    assert s.get(Order, order.id).status == "PENDING"


def test_usd_buy_auto_converts_with_fee(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym, 100)

    [r] = _fill(s, MON)

    assert (r.status, r.shares) == ("FILLED", 100)
    t = s.scalar(select(Trade))
    assert (t.currency, t.fx_rate) == ("USD", D("1.40"))
    charge = s.scalar(select(CashEntry).where(CashEntry.kind == "FX_CHARGE"))
    assert -charge.amount == D("105.00")  # 1.5% of 7000.00 CAD
    assert balances(s, account_id=1) == {"CAD": D("100000") - D("7000") - D("105"),
                                         "USD": D("0.00")}
    fx_rows = s.scalars(select(CashEntry).where(CashEntry.kind.in_(["FX_CONVERT", "FX_CHARGE"])))
    assert {(e.trade_id, e.account_id) for e in fx_rows} == {(t.id, 1)}


def test_fixed_fee_usd_buy_reduced_not_negative(s):  # Review Focus 3
    _account(s, 2)
    for acc_id, cad in ((1, "1000"), (2, "900")):
        update_account(s, acc_id, fx_fee_kind="FIXED", fx_fee_value=D("2.00"))
        deposit(s, D(cad), FRI, account_id=acc_id)
    sym = symbol(s, "UUU", "USD")
    load_bars(s, sym, [bar(FRI, 70.0), bar(MON, 70.0)])
    _buy(s, sym, 10, account_id=1, order_type="LIMIT", limit_price=D("70"))
    _buy(s, sym, 10, account_id=2, order_type="LIMIT", limit_price=D("70"))

    [r1] = _fill(s, MON, account_id=1)
    [r2] = _fill(s, MON, account_id=2)

    assert (r1.status, r1.shares, r1.note) == ("FILLED", 10, "")  # needs exactly 982.00
    assert balances(s, account_id=1) == {"CAD": D("18.00"), "USD": D("0.00")}
    # (900 - 2) / 1.40 / 70 = 9.1632...: a whole-share order is cut to whole shares, never a negative balance
    assert (r2.status, r2.shares, r2.note) == (
        "FILLED", D("9"), "reduced from 10 shares: not enough cash")
    bal = balances(s, account_id=2)
    assert bal["USD"] >= 0 and D("0") <= bal["CAD"] < D("98")  # under one share left


def test_sells_first_then_buys_in_placement_order(s):
    deposit(s, D("100000"), FRI, account_id=1)
    h1, h2, a, b = (symbol(s, t, "CAD") for t in ("HA", "HB", "AAA", "BBB"))
    for sym in (h1, h2, a, b):
        _flat(s, sym)
    hold(s, h1, 1800, "50")
    to_sell = hold(s, h2, 200, "50")  # all cash now invested
    first = _buy(s, a, 200)
    second = _buy(s, b, 200)
    sell = _sell(s, to_sell)

    results = _fill(s, MON)

    assert [(r.order_id, r.status, r.shares) for r in results] == [
        (sell.id, "FILLED", 200), (first.id, "FILLED", 200), (second.id, "REJECTED", 0)]
    assert results[2].note == NO_CASH
    assert to_sell.status == "CLOSED" and to_sell.closed_on == MON
    assert balances(s, account_id=1)["CAD"] == D("0.00")


# --- stops at fill and merging ------------------------------------------------------------


def test_stop_price_mode_and_none_mode(s):
    deposit(s, D("100000"), FRI, account_id=1)
    a, b, c = (symbol(s, t, "CAD") for t in ("AAA", "BBB", "CCC"))
    for sym in (a, b, c):
        _flat(s, sym)
    _buy(s, a, 10, stop_mode="PRICE", stop_value=D("46.5"))
    _buy(s, b, 10, stop_mode="PRICE", stop_value=D("55"))
    _buy(s, c, 10, stop_mode="NONE")

    ra, rb, rc = _fill(s, MON)

    stops = {p.symbol_id: p.stop_price for p in open_positions(s, account_id=1)}
    assert stops == {a.id: D("46.5000"), b.id: None, c.id: None}
    assert (ra.note, rb.note, rc.note) == ("", "stop above fill price ignored", "")


def test_custom_pct_stop(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym, 10, stop_mode="PCT", stop_value=D("5"))
    _fill(s, MON)
    [pos] = open_positions(s, account_id=1)
    assert pos.stop_price == D("47.5000")


def test_adding_shares_replaces_stop_with_new_orders_stop(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 40.0)])
    pos = hold(s, sym, 100, "50")  # stop 45
    _buy(s, sym, 100)  # account stop 10%: stop_for(40) = 36

    [r] = _fill(s, MON)

    assert (r.status, r.shares, r.price) == ("FILLED", 100, D("40.0000"))
    assert open_positions(s, account_id=1) == [pos]
    assert (pos.shares, pos.avg_cost, pos.stop_price) == (200, D("45.0000"), D("36.0000"))


def test_buy_does_not_merge_into_imported_or_other_strategy(s):
    deposit(s, D("100000"), FRI, account_id=1)
    st = strategy(s, "A")
    set_account_strategies(s, 1, [st.id])
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    imported = hold(s, sym, 10, "50")
    imported.source = "IMPORT"
    other = hold(s, sym, 10, "50", strategy_id=st.id)
    s.flush()
    _buy(s, sym, 5)

    _fill(s, MON)

    positions = open_positions(s, account_id=1)
    assert len(positions) == 3
    new = next(p for p in positions if p.id not in (imported.id, other.id))
    assert (new.strategy_id, new.shares, new.source) == (None, 5, "APP")
    assert (imported.shares, other.shares) == (10, 10)


# --- sells --------------------------------------------------------------------------------


def test_partial_sell_keeps_position_open(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 60.0)])
    pos = hold(s, sym, 100, "50")
    order = _sell(s, pos, 40)
    cad = balances(s, account_id=1)["CAD"]

    [r] = _fill(s, MON)

    assert (r.order_id, r.status, r.shares, r.price) == (order.id, "FILLED", 40, D("60.0000"))
    assert (pos.status, pos.shares, pos.avg_cost, pos.closed_on) == (
        "OPEN", 60, D("50.0000"), None)
    t = s.scalar(select(Trade).where(Trade.side == "SELL"))
    assert (t.shares, t.realized_pnl) == (40, D("400.00"))
    assert balances(s, account_id=1)["CAD"] == cad + D("2400.00")


def test_two_partial_sells_equal_one_full_sell(s):  # Review Focus 2
    _account(s, 2)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0), bar(TUE, 42.4888), bar(WED, 60.0),
                       bar(THU, 60.0)])
    for acc in (1, 2):
        update_account(s, acc, commission_per_trade=D("3.33"))
        deposit(s, D("100000"), FRI, account_id=acc)
        _buy(s, sym, 6, account_id=acc)
    _fill(s, MON, 1), _fill(s, MON, 2)
    for acc in (1, 2):
        _buy(s, sym, 4, account_id=acc, now=_evening(MON))  # merges: 10 @ 46.9955
    _fill(s, TUE, 1), _fill(s, TUE, 2)
    [p1] = open_positions(s, account_id=1)
    [p2] = open_positions(s, account_id=2)
    assert (p1.shares, p1.avg_cost) == (10, D("46.9955"))

    # 13.0045 a share: 3 -> 39.0135 and 7 -> 91.0315 each round down, 10 -> 130.045 up.
    _sell(s, p1, 3, account_id=1, now=_evening(TUE))
    _sell(s, p2, 10, account_id=2, now=_evening(TUE))
    _fill(s, WED, 1), _fill(s, WED, 2)
    assert (p1.status, p1.shares, p2.status) == ("OPEN", 7, "CLOSED")
    _sell(s, p1, 7, account_id=1, now=_evening(WED))
    _fill(s, THU, 1)

    sells1 = s.scalars(select(Trade).where(Trade.side == "SELL", Trade.position_id == p1.id)
                       .order_by(Trade.id)).all()
    [full] = s.scalars(select(Trade).where(Trade.side == "SELL", Trade.position_id == p2.id))
    assert p1.status == "CLOSED"
    # buy commissions (2 x 3.33) are allocated once: 30% (rounded) then the remainder
    assert [t.buy_commission_alloc for t in sells1] == [D("2.00"), D("4.66")]
    assert full.buy_commission_alloc == D("6.66")
    # cash(130.045) = 130.05, less buy commissions 6.66, less each sell's own commission
    assert full.realized_pnl == D("130.05") - D("6.66") - D("3.33")
    assert [t.realized_pnl for t in sells1] == [D("33.68"), D("83.05")]
    assert sum(t.realized_pnl for t in sells1) == full.realized_pnl - D("3.33")
    assert [t.avg_cost for t in sells1] == [D("46.9955")] * 2


def test_partial_sells_at_different_prices_book_cumulative_gain(s):
    sym = symbol(s, "AAA", "CAD")
    pos = hold(s, sym, 10, "46.9955")
    prices = ["60.0000", "60.0000", "61.0000"]  # per-sell rounding: 134.04
    trades = [sell_shares(s, pos, n, price=D(p), on=MON, reason="MANUAL", commission=D(0),
                          fx_rate=D(1)) for n, p in zip((3, 3, 4), prices, strict=True)]
    exact = sum((D(p) - D("46.9955")) * n for n, p in zip((3, 3, 4), prices, strict=True))
    assert sum(t.realized_pnl for t in trades) == cash(exact)
    assert pos.status == "CLOSED"


def test_sell_more_than_held_rejected_at_place(s):
    sym = symbol(s, "AAA", "CAD")
    pos = hold(s, sym, 10, "50")
    with pytest.raises(ValueError):
        _sell(s, pos, 11)
    assert s.scalar(select(Order)) is None


def test_sell_requires_open_position_in_this_account(s):
    _account(s, 2)
    sym = symbol(s, "AAA", "CAD")
    other = hold(s, sym, 10, "50", account_id=2)
    with pytest.raises(ValueError):
        _sell(s, other, 5, account_id=1)
    with pytest.raises(ValueError):
        _place(s, "SELL", sym, 5)  # no position_id
    pos = hold(s, sym, 10, "50")
    pos.status = "CLOSED"
    s.flush()
    with pytest.raises(ValueError):
        _sell(s, pos, 5)


def test_duplicate_pending_sell_rejected_buys_never_duplicates(s):
    sym = symbol(s, "AAA", "CAD")
    _buy(s, sym, 5)
    _buy(s, sym, 5)  # each buy is its own ticket
    pos = hold(s, sym, 10, "50")
    _sell(s, pos, 5)
    with pytest.raises(DuplicateOrder):
        _sell(s, pos, 5)


def test_sell_order_for_position_closed_meanwhile_is_rejected(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    pos = hold(s, sym, 10, "50")
    _sell(s, pos)
    pos.status = "CLOSED"  # e.g. a stop fired before the order's fill day
    s.flush()

    [r] = _fill(s, MON)

    assert (r.status, r.note) == ("REJECTED", "position already closed")
    assert s.scalar(select(Trade)) is None


def test_sell_commission_bounded_by_later_dated_debit(s):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym, price=1.0)
    pos = hold(s, sym, 10, "1")  # 990 CAD left
    cash_entry(s, "CAD", "-990", on=TUE)

    trade = sell_shares(s, pos, 10, price=D("1"), on=MON, reason="MANUAL",
                        commission=D("50"), fx_rate=D(1))

    assert trade.commission == D("10.00")  # only the proceeds, not cash spent on TUE
    assert balances(s, account_id=1)["CAD"] == D("0.00")


def test_full_sell_supersedes_sell_signals(s):
    sym = symbol(s, "AAA", "CAD")
    st = strategy(s, "A")
    pos = hold(s, sym, 10, "50", strategy_id=st.id)
    sig = _signal(s, st, sym, side="SELL", position_id=pos.id)
    sell_shares(s, pos, 4, price=D("50"), on=MON, reason="MANUAL", commission=D(0),
                fx_rate=D(1))
    assert sig.status == "NEW"
    sell_shares(s, pos, 6, price=D("50"), on=MON, reason="MANUAL", commission=D(0),
                fx_rate=D(1))
    assert (pos.status, sig.status) == ("CLOSED", "SUPERSEDED")


# --- signals and cancelling ---------------------------------------------------------------


def test_signal_buy_records_action_and_takes_strategy(s):
    deposit(s, D("100000"), FRI, account_id=1)
    st = strategy(s, "A")
    set_account_strategies(s, 1, [st.id])
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    sig = _signal(s, st, sym)

    order = _buy(s, sym, 10, signal_id=sig.id)

    assert order.strategy_id == st.id
    action = s.get(SignalAction, (sig.id, 1))
    assert action.status == "ACTED"
    assert sig.status == "NEW"  # signals are shared; the action is per account
    [r] = _fill(s, MON)
    t = s.scalar(select(Trade))
    assert (r.status, t.reason) == ("FILLED", "SIGNAL")
    assert action.position_id == order.position_id is not None


def test_signal_buy_needs_strategy_assigned_to_account(s):
    st = strategy(s, "A")
    sym = symbol(s, "AAA", "CAD")
    sig = _signal(s, st, sym)
    with pytest.raises(ValueError):
        _buy(s, sym, 10, signal_id=sig.id)
    with pytest.raises(ValueError):
        _buy(s, sym, 10, signal_id=9999)
    assert s.scalar(select(Order)) is None


def test_cancel_restores_signal_for_that_account_only(s):
    _account(s, 2)
    st = strategy(s, "A")
    set_account_strategies(s, 1, [st.id])
    set_account_strategies(s, 2, [st.id])
    sym = symbol(s, "AAA", "CAD")
    sig = _signal(s, st, sym)
    o1 = _buy(s, sym, 10, signal_id=sig.id, account_id=1)
    _buy(s, sym, 10, signal_id=sig.id, account_id=2)

    with pytest.raises(ValueError):
        cancel_order(s, o1.id, account_id=2)  # not account 2's order
    cancel_order(s, o1.id, account_id=1)

    assert o1.status == "CANCELLED"
    assert s.get(SignalAction, (sig.id, 1)) is None
    assert s.get(SignalAction, (sig.id, 2)).status == "ACTED"
    with pytest.raises(ValueError):
        cancel_order(s, o1.id, account_id=1)


# --- validation ---------------------------------------------------------------------------


@pytest.mark.parametrize("kw", [
    {"shares": 0},
    {"order_type": "LIMIT"},
    {"order_type": "LIMIT", "limit_price": D("0")},
    {"limit_price": D("50")},  # MARKET with a limit price
    {"order_type": "STOP"},
    {"tif": "IOC"},
    {"stop_mode": "PCT", "stop_value": D("0")},
    {"stop_mode": "PCT", "stop_value": D("100")},
    {"stop_mode": "PRICE"},
    {"stop_mode": "PRICE", "stop_value": D("-1")},
    {"stop_mode": "NONE", "stop_value": D("5")},
    {"stop_mode": "TRAIL"},
    {"side": "HOLD"},
])
def test_order_request_validation(s, kw):
    sym = symbol(s, "AAA", "CAD")
    args = {"side": "BUY", "symbol_id": sym.id, "shares": 5} | kw
    with pytest.raises(ValueError):
        place_order(s, OrderRequest(**args), account_id=1, now=SAT_NOON)


# --- accounts stay apart ------------------------------------------------------------------


def test_stop_in_one_account_leaves_other(s):  # Review Focus 1
    _account(s, 2)
    for acc in (1, 2):
        deposit(s, D("10000"), FRI, account_id=acc)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 47.0, low=44.0)])
    p1 = hold(s, sym, 100, "50", account_id=1)  # stop 45
    p2 = hold(s, sym, 100, "50", stop_pct="20", account_id=2)  # stop 40
    cad2 = balances(s, account_id=2)

    [t] = process_stops(s, MON, fx_for(MON), account_id=1)

    assert (t.position_id, t.price) == (p1.id, D("45.0000"))
    assert (p1.status, p2.status, p2.shares) == ("CLOSED", "OPEN", 100)
    assert balances(s, account_id=2) == cad2
    assert balances(s, account_id=1)["CAD"] == D("10000") - D("5000") + D("4500")
    assert process_stops(s, MON, fx_for(MON), account_id=2) == []


def test_fills_only_touch_their_account(s):
    _account(s, 2)
    deposit(s, D("10000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    o2 = _buy(s, sym, 5, account_id=2)
    _buy(s, sym, 5, account_id=1)
    [r] = _fill(s, MON, account_id=1)
    assert r.status == "FILLED" and o2.status == "PENDING"
    assert open_positions(s, account_id=2) == []
    assert balances(s, account_id=2)["CAD"] == D("0.00")


# --- cash as of the fill date -------------------------------------------------------------


def test_cad_fill_bounded_by_later_dated_debit(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym, 200)
    cash_entry(s, "CAD", "-96000", on=TUE)  # e.g. a manual convert made "today"

    [r] = _fill(s, MON)

    assert (r.status, r.shares) == ("FILLED", 80)  # 4000 / 50, not 200
    assert balances(s, as_of=MON, account_id=1)["CAD"] >= 0
    assert balances(s, account_id=1)["CAD"] == D("0.00")


def test_usd_fill_bounded_by_later_dated_debit(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym, 142)
    cash_entry(s, "CAD", "-95000", on=TUE)

    [r] = _fill(s, MON)

    # 5000 / (50 * 1.40 * 1.015) = 70.37...; the conversion must not raise
    assert (r.status, r.shares) == ("FILLED", D("70"))
    for bal in (balances(s, account_id=1), balances(s, as_of=MON, account_id=1)):
        assert bal["CAD"] >= 0 and bal["USD"] >= 0


def test_fill_uses_cash_as_of_fill_date(s):
    deposit(s, D("5000"), FRI, account_id=1)
    deposit(s, D("50000"), WED, account_id=1)  # made "today", after the replayed day
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym, 142)

    [r] = _fill(s, MON)

    assert (r.status, r.shares) == ("FILLED", D("70"))
    bal = balances(s, as_of=MON, account_id=1)
    assert D("0") <= bal["CAD"] < D("60")  # 0.37 of a share left unspent


def test_fractional_order_is_still_cut_to_four_places(s):
    deposit(s, D("5000"), FRI, account_id=1)
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym, D("142.5"))

    [r] = _fill(s, MON)

    assert (r.status, r.shares) == ("FILLED", D("70.3730"))
    bal = balances(s, as_of=MON, account_id=1)
    assert bal["USD"] == D("0.00") and D("0") <= bal["CAD"] < D("0.05")


# --- affordability ------------------------------------------------------------------------


def test_max_affordable_shares():
    cad = {"CAD": D("1000.00"), "USD": D("0.00")}
    # (1000 - 10) / 99 = 10: exactly ten shares
    assert max_affordable_shares(D("99"), "CAD", cad, D("1.40"), PCT_FEE, D("10")) == 10
    usd = {"CAD": D("5000.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("50"), "USD", usd, D("1.40"), PCT_FEE, D("0")) == D("70.3730")
    assert max_affordable_shares(D("50"), "USD", usd, D("1.40"), PCT_FEE, D("0"),
                                 whole_shares=True) == 70
    mixed = {"CAD": D("0.00"), "USD": D("100.00")}
    assert max_affordable_shares(D("50"), "USD", mixed, D("1.40"), PCT_FEE, D("1")) == D("1.98")
    # The answer is the largest amount the ledger can book: its cost rounds to at most the
    # cash, and one more 0.0001 share would not.
    cheap = {"CAD": D("10.00"), "USD": D("0.00")}
    n = max_affordable_shares(D("0.37"), "CAD", cheap, D("1.40"), PCT_FEE, D("0"))
    assert n == D("27.0405") and cash(D("0.37") * n) == D("10.00")
    assert cash(D("0.37") * (n + D("0.0001"))) > D("10.00")
    broke = {"CAD": D("0.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("50"), "USD", broke, D("1.40"), PCT_FEE, D("1")) == 0


def test_max_affordable_shares_respects_rounding():
    for cad_bal in ("71.05", "71.06", "71.04", "142.10", "142.09"):
        bal = {"CAD": D(cad_bal), "USD": D("0.00")}
        n = max_affordable_shares(D("50"), "USD", bal, D("1.40"), PCT_FEE, D("0"))

        def left(k, bal=bal):
            cad_amt = cash(D(50) * k * D("1.40"))
            return bal["CAD"] - cad_amt - cash(cad_amt * D("0.015"))

        assert left(n) >= 0
        assert left(n + 1) < 0  # n is the maximum


def test_no_position_without_fill(s):
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym, 5)
    assert s.scalar(select(Position)) is None


# --- splits while orders are pending ------------------------------------------------------


def test_split_rescales_gtc_limit_buy_below_market(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 25.0), bar(MON, 25.0, low=24.0), bar(TUE, 23.0, low=22.0)])
    order = _buy(s, sym, 10, order_type="LIMIT", limit_price=D("45"), tif="GTC")

    apply_split(s, sym.id, Fraction(2))

    assert (order.shares, order.limit_price, order.stop_value) == (20, D("22.5000"), D("10"))
    assert _fill(s, MON) == []  # 25 is above the 22.50 limit: the ticket still waits
    assert order.status == "PENDING"
    [r] = _fill(s, TUE)
    assert (r.status, r.shares, r.price) == ("FILLED", 20, D("22.5000"))


def test_split_rescales_pending_full_sell(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 25.0), bar(MON, 25.0)])
    pos = hold(s, sym, 100, "50")
    order = _sell(s, pos)

    apply_split(s, sym.id, Fraction(2))

    assert (pos.shares, order.shares) == (200, 200)
    [r] = _fill(s, MON)
    assert (r.status, r.shares, r.price) == ("FILLED", 200, D("25.0000"))
    assert pos.status == "CLOSED"


def test_split_rescales_price_stop_buy(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 25.0), bar(MON, 25.0)])
    order = _buy(s, sym, 10, stop_mode="PRICE", stop_value=D("45"))

    apply_split(s, sym.id, Fraction(2))

    assert (order.shares, order.stop_value) == (20, D("22.5000"))
    [r] = _fill(s, MON)
    [pos] = open_positions(s, account_id=1)
    assert (r.status, r.shares, r.note) == ("FILLED", 20, "")
    assert pos.stop_price == D("22.5000")


def test_reverse_split_rescales_limit_sell_and_cancels_zero_share_orders(s):
    _account(s, 2)
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 100.0)])
    pos = hold(s, sym, 100, "50")
    sell = _sell(s, pos, order_type="LIMIT", limit_price=D("60"), tif="GTC")
    tiny = _buy(s, sym, D("0.0001"), account_id=2)

    apply_split(s, sym.id, Fraction(1, 2))

    assert (sell.shares, sell.limit_price) == (50, D("120.0000"))
    assert (tiny.status, tiny.note) == ("CANCELLED", "cancelled: split left 0 shares")
    assert _fill(s, MON) == []  # high 101 < 120: the take-profit does not fire
    assert (sell.status, pos.status) == ("PENDING", "OPEN")


def test_max_affordable_counts_the_ledgers_half_cent_rounding():
    # 3.3349 x 3 = 10.0047, which the ledger books as 10.00; 3.3350 x 3 books as 10.01.
    cad = {"CAD": D("10.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("3"), "CAD", cad, D("1.40"), PCT_FEE, D("0")) == D("3.3349")


def test_reverse_split_closes_a_position_left_with_nothing(s):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 100.0)])
    pos = hold(s, sym, D("0.0005"), "50")

    apply_split(s, sym.id, Fraction(1, 10), on=MON)

    assert (pos.shares, pos.status, pos.closed_on) == (0, "CLOSED", MON)
    assert open_positions(s, account_id=1) == []


def test_split_rescales_plans_in_every_account(s):
    from invstr.accounts import create_account
    from invstr.models import HoldingPlan, PlanEvent, PlanStep
    from invstr.paper import plans
    from invstr.paper.plans import PlanBody
    sym = symbol(s, "AAA")
    other = create_account(s, "Second")
    trig = {"kind": "PRICE", "op": "below", "value": "40"}
    for acct in (1, other.id):
        p = plans.create_plan(s, account_id=acct, symbol_id=sym.id, today=FRI)
        plans.save_plan(s, p.id, PlanBody.model_validate({
            "exit_price": "20", "steps": [
                {"amount_kind": "SHARES", "amount": "10", "trigger": trig},
                {"amount_kind": "CAD", "amount": "500", "trigger": trig}]}), today=FRI)
    done = s.scalars(select(PlanStep).order_by(PlanStep.id)).first()
    done.status = "DONE"
    s.flush()
    apply_split(s, sym.id, Fraction(4), on=FRI)
    s.expire_all()
    for plan in s.scalars(select(HoldingPlan)):
        assert plan.exit_price == D("5")
    steps = s.scalars(select(PlanStep).order_by(PlanStep.id)).all()
    assert [(x.amount, x.trigger["value"]) for x in steps] == [
        (D("10"), "40"), (D("500"), "10.0000"),
        (D("40"), "10.0000"), (D("500"), "10.0000")]
    assert [e.kind for e in s.scalars(select(PlanEvent)) if e.kind == "SPLIT"] == ["SPLIT"] * 2
