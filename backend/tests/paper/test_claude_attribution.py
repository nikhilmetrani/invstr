from datetime import datetime

import pytest
from sqlalchemy import select

from invstr.calendar import TORONTO
from invstr.models import HoldingPlan, Order, PlanEvent, Position, Trade
from invstr.money import D
from invstr.paper import plans
from invstr.paper.cash import deposit
from invstr.paper.orders import OrderRequest, fill_orders_for, place_order
from invstr.paper.stops import process_stops
from invstr.strategies import create_strategy, duplicate_strategy
from tests.paper.helpers import FRI, MON, TUE, bar, fx_for, hold, load_bars, symbol

SAT_NOON = datetime(2026, 11, 21, 12, 0, tzinfo=TORONTO)


def _buy(s, sym, shares, **kw):
    return place_order(s, OrderRequest(side="BUY", symbol_id=sym.id, shares=shares, **kw),
                       account_id=1, now=SAT_NOON)


def _fill(s, d):
    return fill_orders_for(s, d, fx_for(d), account_id=1)


def _setup(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0)])
    return sym


def test_order_stores_attribution(s):
    sym = _setup(s)
    o = _buy(s, sym, 5, created_by="claude", reason="momentum")
    assert (o.created_by, o.reason) == ("claude", "momentum")
    o2 = _buy(s, sym, 5)
    assert (o2.created_by, o2.reason) == (None, None)


def test_reason_too_long_rejected():
    with pytest.raises(ValueError):
        OrderRequest(side="BUY", symbol_id=1, shares=1, created_by="claude", reason="x" * 201)


def test_claude_buy_opens_separate_position(s):
    sym = _setup(s)
    mine = hold(s, sym, 10, "50")
    _buy(s, sym, 5, created_by="claude", reason="why")
    _fill(s, MON)
    open_ = list(s.scalars(select(Position).where(Position.status == "OPEN")))
    assert len(open_) == 2
    new = next(p for p in open_ if p.id != mine.id)
    assert (new.created_by, new.reason, new.shares) == ("claude", "why", 5)
    assert (mine.shares, mine.created_by) == (10, None)


def test_two_claude_buys_do_not_merge(s):
    sym = _setup(s)
    _buy(s, sym, 5, created_by="claude")
    _fill(s, MON)
    load_bars(s, sym, [bar(TUE, 50.0)])
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=D("3"), fill_on=TUE,
                created_by="claude", status="PENDING", stop_mode="NONE"))
    s.flush()
    _fill(s, TUE)
    assert s.query(Position).filter(Position.created_by == "claude").count() == 2


def test_owner_buy_merges_into_owner_not_claude(s):
    sym = _setup(s)
    _buy(s, sym, 5, created_by="claude")
    _fill(s, MON)
    claude_pos = s.scalar(select(Position))
    mine = hold(s, sym, 10, "50")
    load_bars(s, sym, [bar(TUE, 50.0)])
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=D("2"), fill_on=TUE,
                status="PENDING", stop_mode="NONE"))
    s.flush()
    _fill(s, TUE)
    assert (mine.shares, claude_pos.shares) == (12, 5)
    assert s.query(Position).count() == 2


def test_claude_position_sell_and_stop_keep_trades_on_it(s):
    sym = _setup(s)
    o = _buy(s, sym, 10, created_by="claude", stop_mode="PRICE", stop_value=D("45"))
    _fill(s, MON)
    pos = s.scalar(select(Position))
    assert pos.stop_price == D("45")
    load_bars(s, sym, [bar(TUE, 47.0, low=44.0)])
    [t] = process_stops(s, TUE, account_id=1)
    assert (t.position_id, t.reason) == (pos.id, "STOP")
    assert {t.position_id for t in s.scalars(select(Trade))} == {pos.id}
    assert o.created_by == "claude"


def test_claude_position_manual_sell(s):
    sym = _setup(s)
    _buy(s, sym, 10, created_by="claude")
    _fill(s, MON)
    pos = s.scalar(select(Position))
    load_bars(s, sym, [bar(TUE, 50.0)])
    place_order(s, OrderRequest(side="SELL", symbol_id=sym.id, shares=4, position_id=pos.id),
                account_id=1, now=datetime(2026, 11, 23, 18, tzinfo=TORONTO))
    _fill(s, TUE)
    assert pos.shares == 6
    assert {t.position_id for t in s.scalars(select(Trade))} == {pos.id}


def test_strategy_attribution(s):
    st = create_strategy(s, name="C", definition=_defn(), watchlist_ids=[],
                         created_by="claude", reason="idea")
    assert (st.created_by, st.reason) == ("claude", "idea")
    plain = create_strategy(s, name="P", definition=_defn(), watchlist_ids=[])
    assert (plain.created_by, plain.reason) == (None, None)
    dup = duplicate_strategy(s, plain.id, created_by="claude", reason="copy")
    assert (dup.created_by, dup.reason) == ("claude", "copy")
    assert duplicate_strategy(s, st.id).created_by is None


def _defn():
    import copy

    from invstr.strategy.rules import SEED_RSI_DEF
    return copy.deepcopy(SEED_RSI_DEF)


def test_log_claude_event(s):
    sym = symbol(s, "AAA")
    plan = plans.create_plan(s, account_id=1, symbol_id=sym.id, today=FRI)
    plans.log_claude(s, plan, "tightened exit", today=MON)
    ev = s.scalar(select(PlanEvent).where(PlanEvent.kind == "CLAUDE"))
    assert (ev.plan_id, ev.text, ev.date) == (plan.id, "tightened exit", MON)
    assert s.scalar(select(HoldingPlan)) is plan
    with pytest.raises(ValueError):
        plans.log_claude(s, plan, "x" * 201, today=MON)
