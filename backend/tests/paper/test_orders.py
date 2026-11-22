from datetime import date, datetime

import pytest
from sqlalchemy import select

from invstr.app_settings import AppSettings
from invstr.calendar import TORONTO
from invstr.models import CashEntry, Order, Position, Signal, Trade
from invstr.money import D, cash
from invstr.paper.cash import balances, deposit
from invstr.paper.orders import (
    NO_CASH,
    DuplicateOrder,
    cancel_order,
    fill_orders_for,
    max_affordable_shares,
    place_order,
)
from invstr.paper.positions import close_position, exposure_for_symbol, open_positions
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
SETTINGS = AppSettings()


def _signal(s, st, sym, rank=0.3):
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="BUY",
                 close=D("50"), indicator_value=25.0, rank_score=rank)
    s.add(sig)
    s.flush()
    return sig


def _buy(s, sym, **kw):
    return place_order(s, side="BUY", symbol_id=sym.id, strategy_id=kw.pop("strategy_id", None),
                       now=SAT_NOON, **kw)


def _flat(s, sym, price=50.0):
    load_bars(s, sym, [bar(FRI, price), bar(MON, price)])


def test_signal_buy_fills_at_next_open_resized(s):
    deposit(s, D("100000"), FRI)
    st = strategy(s, "A")
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    sig = _signal(s, st, sym)
    order = _buy(s, sym, strategy_id=st.id, signal_id=sig.id, rank_score=0.3)
    assert order.fill_on == MON
    assert sig.status == "ACTED"

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.order_id, r.status, r.shares, r.price) == (order.id, "FILLED", 200, D("50.0000"))
    assert order.status == "FILLED"
    [pos] = open_positions(s)
    assert (pos.strategy_id, pos.shares, pos.avg_cost, pos.stop_price) == (
        st.id, 200, D("50.0000"), D("45.0000"))
    [t] = s.scalars(select(Trade)).all()
    assert (t.side, t.reason, t.fx_rate, t.fill_date) == ("BUY", "SIGNAL", D(1), MON)
    assert balances(s) == {"CAD": D("90000.00"), "USD": D("0.00")}
    buy = s.scalar(select(CashEntry).where(CashEntry.kind == "BUY"))
    assert (buy.amount, buy.trade_id) == (D("-10000.00"), t.id)


def test_usd_buy_auto_converts_with_charge(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares) == ("FILLED", 142)
    t = s.scalar(select(Trade))
    assert (t.currency, t.fx_rate, t.reason) == ("USD", D("1.40"), "MANUAL")
    bal = balances(s)
    assert bal["USD"] == D("0.00")
    charge = s.scalar(select(CashEntry).where(CashEntry.kind == "FX_CHARGE"))
    assert -charge.amount == cash(D(142) * 50 * D("1.40") * D("0.015")) == D("149.10")
    assert bal["CAD"] == D("100000") - D("9940.00") - D("149.10")
    fx_rows = s.scalars(select(CashEntry).where(CashEntry.kind.in_(["FX_CONVERT", "FX_CHARGE"])))
    assert {e.trade_id for e in fx_rows} == {t.id}


def test_insufficient_cash_reduces_shares_never_negative(s):  # Review Focus 4
    deposit(s, D("100000"), FRI)
    big = symbol(s, "BIG", "CAD")
    load_bars(s, big, [bar(FRI, 100.0), bar(MON, 100.0)])
    hold(s, big, 950, "100")  # 95000 in a position, 5000 CAD cash left
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    # Risk sizing alone says 142; cash allows floor(5000 / (50 * 1.40 * 1.015)) == 70.
    assert (r.status, r.shares) == ("FILLED", 70)
    assert "142" in r.note
    bal = balances(s)
    assert bal["CAD"] >= 0 and bal["USD"] >= 0
    assert bal == {"CAD": D("5000") - D("4900.00") - D("73.50"), "USD": D("0.00")}


def test_zero_room_rejects_with_reason(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    hold(s, sym, 200, "50")  # planned loss 1000 == 1% budget; exposure 10000 == cap
    order = _buy(s, sym)
    before = balances(s)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares, r.price, r.note) == ("REJECTED", 0, None,
                                                     "no room under risk limits")
    assert (order.status, order.note) == ("REJECTED", "no room under risk limits")
    assert s.scalar(select(Trade)) is None
    assert balances(s) == before


def test_order_waits_when_no_bar(s):  # Review Focus 1
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "UUU", "USD")
    wed, thu, fri2 = date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0), bar(wed, 50.0), bar(fri2, 50.0)])
    order = place_order(s, side="BUY", symbol_id=sym.id, strategy_id=None,
                        now=datetime(2026, 11, 25, 18, 0, tzinfo=TORONTO))
    order.fill_on = thu  # US Thanksgiving: no NYSE bar
    s.flush()

    assert fill_orders_for(s, thu, fx_for(thu), SETTINGS) == []
    assert order.status == "PENDING"

    [r] = fill_orders_for(s, fri2, fx_for(fri2), SETTINGS)
    assert (r.order_id, r.status, r.shares) == (order.id, "FILLED", 142)


def test_sells_before_buys_and_rank_order(s):
    deposit(s, D("100000"), FRI)
    h1, h2, a, b = (symbol(s, t, "CAD") for t in ("HA", "HB", "AAA", "BBB"))
    for sym in (h1, h2, a, b):
        _flat(s, sym)
    hold(s, h1, 1800, "50")
    to_sell = hold(s, h2, 200, "50")  # all cash now invested
    assert balances(s)["CAD"] == D("0.00")
    low = _buy(s, a, rank_score=0.1)
    high = _buy(s, b, rank_score=0.3)
    sell = place_order(s, side="SELL", symbol_id=h2.id, strategy_id=None, now=SAT_NOON,
                       position_id=to_sell.id)

    results = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert [(r.order_id, r.status, r.shares) for r in results] == [
        (sell.id, "FILLED", 200),
        (high.id, "FILLED", 200),
        (low.id, "REJECTED", 0),
    ]
    assert results[2].note == "not enough cash"
    assert to_sell.status == "CLOSED" and to_sell.closed_on == MON
    t = s.scalar(select(Trade).where(Trade.side == "SELL"))
    assert (t.price, t.realized_pnl, t.reason) == (D("50.0000"), D("0.00"), "MANUAL")
    assert balances(s)["CAD"] == D("0.00")


def test_manual_buy_fills_before_ranked(s):
    deposit(s, D("100000"), FRI)
    h, a, b = (symbol(s, t, "CAD") for t in ("HA", "AAA", "BBB"))
    for sym in (h, a, b):
        _flat(s, sym)
    hold(s, h, 1800, "50")  # 10000 cash left: room for one buy
    ranked = _buy(s, a, rank_score=0.9)
    manual = _buy(s, b)

    results = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert [(r.order_id, r.status) for r in results] == [
        (manual.id, "FILLED"), (ranked.id, "REJECTED")]


def test_sell_realized_pnl_with_commission(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 45.0), bar(MON, 50.0)])
    pos = hold(s, sym, 100, "40")
    place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None, now=SAT_NOON,
                position_id=pos.id)

    [r] = fill_orders_for(s, MON, fx_for(MON), AppSettings(commission_per_trade=D("5")))

    t = s.scalar(select(Trade))
    assert (r.status, t.price, t.commission, t.realized_pnl) == (
        "FILLED", D("50.0000"), D("5.00"), D("995.00"))
    assert balances(s)["CAD"] == D("100000") - D("4000") + D("5000") - D("5")


def test_add_to_position_resets_stop_to_avg_cost(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 40.0)])
    pos = hold(s, sym, 100, "50")
    # Remaining risk budget at 0.9%: (900 - 500) / 4 = 100 shares at 40.
    _buy(s, sym, risk_pct=D("0.9"))

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares, r.price) == ("FILLED", 100, D("40.0000"))
    assert open_positions(s) == [pos]
    assert (pos.shares, pos.avg_cost, pos.stop_price) == (200, D("45.0000"), D("40.5000"))


def test_positions_separate_per_strategy(s):
    deposit(s, D("100000"), FRI)
    st = strategy(s, "A")
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym, strategy_id=st.id, rank_score=0.2)
    _buy(s, sym, risk_pct=D("0.5"))  # manual fills first: 100 shares

    results = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert [(r.status, r.shares) for r in results] == [("FILLED", 100), ("FILLED", 100)]
    positions = open_positions(s)
    assert sorted((p.strategy_id or 0, p.shares) for p in positions) == [(0, 100), (st.id, 100)]
    assert [p.strategy_id for p in open_positions(s, None)] == [None]
    assert [p.strategy_id for p in open_positions(s, st.id)] == [st.id]
    assert exposure_for_symbol(s, sym.id, D("50"), D("1")) == (D("1000"), D("10000"))


def test_duplicate_pending_order_rejected(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _buy(s, sym)
    with pytest.raises(DuplicateOrder):
        _buy(s, sym)
    pos = hold(s, sym, 10, "50")
    place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None, now=SAT_NOON,
                position_id=pos.id)
    with pytest.raises(DuplicateOrder):
        place_order(s, side="SELL", symbol_id=sym.id, strategy_id=7, now=SAT_NOON,
                    position_id=pos.id)


def test_sell_requires_open_position(s):
    sym = symbol(s, "AAA", "CAD")
    with pytest.raises(ValueError):
        place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None, now=SAT_NOON)
    pos = hold(s, sym, 10, "50")
    pos.status = "CLOSED"
    s.flush()
    with pytest.raises(ValueError):
        place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None, now=SAT_NOON,
                    position_id=pos.id)


def test_cancel_returns_signal_to_new(s):
    st = strategy(s, "A")
    sym = symbol(s, "AAA", "CAD")
    sig = _signal(s, st, sym)
    order = _buy(s, sym, strategy_id=st.id, signal_id=sig.id, rank_score=0.3)
    assert sig.status == "ACTED"

    cancel_order(s, order.id)

    assert (order.status, sig.status) == ("CANCELLED", "NEW")
    with pytest.raises(ValueError):
        cancel_order(s, order.id)


def test_sell_order_for_position_closed_meanwhile_is_rejected(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    pos = hold(s, sym, 10, "50")
    place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None, now=SAT_NOON,
                position_id=pos.id)
    pos.status = "CLOSED"  # e.g. a stop fired before the order's fill day
    s.flush()

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.note) == ("REJECTED", "position already closed")
    assert s.scalar(select(Trade)) is None


def test_max_affordable_shares():
    cad = {"CAD": D("1000.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("99"), "CAD", cad, D("1.40"), D("1.5"), D("10")) == 10
    usd = {"CAD": D("5000.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("50"), "USD", usd, D("1.40"), D("1.5"), D("0")) == 70
    mixed = {"CAD": D("0.00"), "USD": D("100.00")}
    assert max_affordable_shares(D("50"), "USD", mixed, D("1.40"), D("1.5"), D("1")) == 1
    broke = {"CAD": D("0.00"), "USD": D("0.00")}
    assert max_affordable_shares(D("50"), "USD", broke, D("1.40"), D("1.5"), D("1")) == 0


def test_max_affordable_shares_respects_rounding():
    # Exactly-at-the-limit cases must never leave a balance at -0.01 after rounding.
    for cad_bal in ("71.05", "71.06", "71.04", "142.10", "142.09"):
        bal = {"CAD": D(cad_bal), "USD": D("0.00")}
        n = max_affordable_shares(D("50"), "USD", bal, D("1.40"), D("1.5"), D("0"))
        def left(k, bal=bal):
            cad_amt = cash(D(50) * k * D("1.40"))
            return bal["CAD"] - cad_amt - cash(cad_amt * D("0.015"))
        assert left(n) >= 0
        assert left(n + 1) < 0  # n is the maximum


def test_orders_untouched_before_fill_on(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    order = _buy(s, sym)
    order.fill_on = date(2026, 11, 24)
    s.flush()
    assert fill_orders_for(s, MON, fx_for(MON), SETTINGS) == []
    assert s.get(Order, order.id).status == "PENDING"
    assert s.scalar(select(Position)) is None


def test_realized_pnl_includes_buy_commissions(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    tue, wed = date(2026, 11, 24), date(2026, 11, 25)
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0), bar(tue, 40.0), bar(wed, 60.0)])
    st = AppSettings(commission_per_trade=D("5"))
    _buy(s, sym, risk_pct=D("0.5"))  # 100 @ 50
    [r1] = fill_orders_for(s, MON, fx_for(MON), st)
    place_order(s, side="BUY", symbol_id=sym.id, strategy_id=None,
                now=datetime(2026, 11, 23, 18, 0, tzinfo=TORONTO), risk_pct=D("0.9005"))
    # Portfolio 99995 after the first commission: (900.45 - 500) / 4 -> 100 @ 40 (merge).
    [r2] = fill_orders_for(s, tue, fx_for(tue), st)
    [pos] = open_positions(s)
    assert (r1.shares, r2.shares, pos.shares, pos.avg_cost) == (100, 100, 200, D("45.0000"))
    assert pos.stop_price == D("40.5000")  # avg_cost stays price-only
    place_order(s, side="SELL", symbol_id=sym.id, strategy_id=None,
                now=datetime(2026, 11, 24, 18, 0, tzinfo=TORONTO), position_id=pos.id)

    [r3] = fill_orders_for(s, wed, fx_for(wed), st)

    t = s.scalar(select(Trade).where(Trade.side == "SELL"))
    # (60 - 45) * 200 - 5 (sell) - 5 - 5 (two buys)
    assert (r3.status, t.realized_pnl) == ("FILLED", D("2985.00"))


def test_fill_uses_cash_as_of_fill_date(s):
    deposit(s, D("100000"), FRI)
    big = symbol(s, "BIG", "CAD")
    load_bars(s, big, [bar(FRI, 100.0), bar(MON, 100.0)])
    hold(s, big, 950, "100")  # 5000 CAD cash as of MON
    deposit(s, D("50000"), date(2026, 11, 25))  # made "today", after the replayed day
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares) == ("FILLED", 70)  # not 142
    bal = balances(s, as_of=MON)
    assert bal["CAD"] >= 0 and bal["USD"] >= 0
    assert bal == {"CAD": D("26.50"), "USD": D("0.00")}


def test_unknown_signal_leaves_nothing(s):
    sym = symbol(s, "AAA", "CAD")
    with pytest.raises(ValueError):
        _buy(s, sym, signal_id=9999)
    assert s.scalar(select(Order)) is None


# --- F1: never spend cash a later-dated entry already relies on ----------------------------


def test_cad_fill_bounded_by_later_dated_debit(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym)
    cash_entry(s, "CAD", "-96000", on=TUE)  # e.g. a manual convert made "today"

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares) == ("FILLED", 80)  # 4000 / 50, not 200
    assert NO_CASH in r.note
    assert balances(s, as_of=MON)["CAD"] >= 0
    assert balances(s)["CAD"] == D("0.00")


def test_cad_fill_rejected_when_later_debit_uses_everything(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym)
    _buy(s, sym)
    cash_entry(s, "CAD", "-100000", on=TUE)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.note) == ("REJECTED", NO_CASH)
    assert balances(s) == {"CAD": D("0.00"), "USD": D("0.00")}


def test_usd_fill_bounded_by_later_dated_debit(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym)
    cash_entry(s, "CAD", "-95000", on=TUE)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    # floor(5000 / (50 * 1.40 * 1.015)) == 70, the conversion must not raise
    assert (r.status, r.shares) == ("FILLED", 70)
    for bal in (balances(s), balances(s, as_of=MON)):
        assert bal["CAD"] >= 0 and bal["USD"] >= 0


def test_usd_fill_bounded_by_later_dated_usd_spend(s):
    deposit(s, D("100000"), FRI)
    cash_entry(s, "USD", "7000", on=FRI)
    cash_entry(s, "USD", "-7000", on=TUE)  # USD spent after the fill day
    sym = symbol(s, "UUU", "USD")
    _flat(s, sym)
    _buy(s, sym)

    [r] = fill_orders_for(s, MON, fx_for(MON), SETTINGS)

    assert (r.status, r.shares) == ("FILLED", 156)  # 10% of 109800 CAD portfolio
    for bal in (balances(s), balances(s, as_of=MON)):
        assert bal["CAD"] >= 0 and bal["USD"] >= 0
    assert balances(s)["USD"] == D("0.00")  # whole cost was converted from CAD


def test_close_commission_bounded_by_later_dated_debit(s):
    deposit(s, D("1000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    _flat(s, sym, price=1.0)
    pos = hold(s, sym, 10, "1")  # 990 CAD left
    cash_entry(s, "CAD", "-990", on=TUE)
    settings = AppSettings(commission_per_trade=D("50"))

    trade = close_position(s, pos, price=D("1"), on=MON, reason="MANUAL",
                           commission=settings.commission_per_trade, fx_rate=D(1))

    assert trade.commission == D("10.00")  # only the proceeds, not cash spent on TUE
    assert balances(s)["CAD"] == D("0.00")
