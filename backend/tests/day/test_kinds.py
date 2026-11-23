from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import (
    create_account,
    day_settings,
    list_accounts,
    set_account_strategies,
    update_day_settings,
)
from invstr.day.library import DAY_LIBRARY
from invstr.engine.daily_run import run_day
from invstr.engine.signals import generate_signals
from invstr.models import (
    AccountSnapshot,
    Bar,
    Position,
    Signal,
    Strategy,
    Trade,
)
from invstr.paper.imports import import_snapshot
from invstr.paper.orders import OrderRequest, place_order
from invstr.paper.plans import PlanBody, create_plan, save_plan
from invstr.seed import seed
from invstr.services.strategies import compare_rows
from invstr.strategies import create_strategy
from tests.engine.test_daily_run import D_LAST, START, _world
from tests.paper.helpers import FRI, MON, hold, symbol

DAY_DEF = DAY_LIBRARY[0][1]


def day_account(s, name="Day"):
    return create_account(s, name, kind="DAY", starting_cash_cad=Decimal(1000), on=FRI)


def day_strategy(s, name="Scalp"):
    return create_strategy(s, name=name, definition=DAY_DEF, watchlist_ids=[],
                           kind="DAY")


def test_defaults_and_list_hides_replay(s):
    seed(s, START)
    day = day_account(s)
    rep = create_account(s, "Replay", kind="REPLAY")
    assert day.kind == "DAY" and day.risk_pct == Decimal("0.5")
    assert rep.kind == "REPLAY"
    ds = day_settings(s, day.id)
    assert (ds.max_daily_loss_kind, ds.max_daily_loss_value) == ("PCT", Decimal(2))
    assert (ds.max_trades_per_day, ds.max_open_positions) == (10, 5)
    assert (ds.no_buys_after, ds.slippage_pct, ds.sell_at_close) == (
        "15:30", Decimal("0.05"), True)
    names = [a.name for a in list_accounts(s)]
    assert "Day" in names and "Replay" not in names
    assert all(a.kind == "INVESTING" for a in list_accounts(s) if a.name != "Day")


def test_kind_mismatch_in_assignment(s):
    seed(s, START)
    day = day_account(s)
    inv = s.scalar(select(Strategy).where(Strategy.kind == "INVESTING"))
    with pytest.raises(ValueError, match="is an investment strategy"):
        set_account_strategies(s, day.id, [inv.id])
    ds = day_strategy(s)
    with pytest.raises(ValueError, match="is a day-trading strategy"):
        set_account_strategies(s, 1, [ds.id])
    set_account_strategies(s, day.id, [ds.id])


def test_day_settings_validation(s):
    day = day_account(s)
    with pytest.raises(ValueError, match="no_buys_after"):
        update_day_settings(s, day.id, no_buys_after="25:00", today=FRI)
    with pytest.raises(ValueError, match="unknown day setting"):
        update_day_settings(s, day.id, nope=1, today=FRI)
    assert update_day_settings(s, day.id, max_open_positions=3, today=FRI).max_open_positions == 3


def test_sell_at_close_change_takes_effect_next_session(s):
    day = day_account(s)
    assert day_settings(s, day.id).sell_at_close_from is None
    ds = update_day_settings(s, day.id, sell_at_close=False, today=FRI)
    assert ds.sell_at_close is False and ds.sell_at_close_from == MON  # Friday -> Monday
    ds = update_day_settings(s, day.id, sell_at_close=True, today=date(2026, 11, 23))
    assert ds.sell_at_close_from == date(2026, 11, 24)


def test_run_day_skips_day_account_trading_but_snapshots(s):
    sym, src = _world(s)
    day = day_account(s)
    s.commit()
    # the bars are ~61 on D_LAST; a stop of 1000 is far above the day's low
    pos = hold(s, sym, 10, "50", on=START, account_id=day.id)
    pos.stop_price = Decimal(1000)
    control = hold(s, sym, 10, "50", on=START, account_id=1)
    control.stop_price = Decimal(1000)
    rep = create_account(s, "Replay", kind="REPLAY", starting_cash_cad=Decimal(5), on=START)
    s.commit()
    run_day(s, D_LAST, [src], late=False)
    assert s.scalar(select(Trade).where(Trade.position_id == control.id)).reason == "STOP"
    assert s.get(Position, control.id).status == "CLOSED"
    assert s.scalar(select(Trade).where(Trade.position_id == pos.id)) is None
    assert s.get(Position, pos.id).status == "OPEN"
    assert s.get(AccountSnapshot, (day.id, D_LAST)) is not None
    assert s.get(AccountSnapshot, (rep.id, D_LAST)) is None
    assert s.get(AccountSnapshot, (1, D_LAST)) is not None


def test_generate_signals_ignores_day_strategies(s):
    _, src = _world(s)
    day = day_account(s)
    ds = day_strategy(s)
    set_account_strategies(s, day.id, [ds.id])
    s.commit()
    run_day(s, D_LAST, [src], late=False)
    assert s.scalar(select(Bar.date).limit(1)) is not None
    assert s.scalars(select(Signal).where(Signal.strategy_id == ds.id)).all() == []
    generate_signals(s, D_LAST, late=False)
    assert s.scalars(select(Signal).where(Signal.strategy_id == ds.id)).all() == []


def test_place_order_refused_on_day_account(s):
    day = day_account(s)
    sym = symbol(s, "AAA")
    from datetime import UTC, datetime
    req = OrderRequest(side="BUY", symbol_id=sym.id, shares=Decimal(1))
    with pytest.raises(ValueError, match="day-trading accounts use bracket orders"):
        place_order(s, req, account_id=day.id, now=datetime(2026, 11, 20, 15, tzinfo=UTC))


def test_import_refused_on_day_account(s):
    day = day_account(s)
    with pytest.raises(ValueError, match="day-trading"):
        import_snapshot(s, account_id=day.id, rows=[], cash={}, on=FRI, replace=True)


def test_plans_refused_on_day_account(s):
    day = day_account(s)
    sym = symbol(s, "AAA")
    with pytest.raises(ValueError, match="day-trading"):
        create_plan(s, account_id=day.id, symbol_id=sym.id, today=FRI)
    from invstr.models import HoldingPlan
    plan = HoldingPlan(account_id=day.id, symbol_id=sym.id, created_at=datetime_of(FRI))
    s.add(plan)
    s.flush()
    with pytest.raises(ValueError, match="day-trading"):
        save_plan(s, plan.id, PlanBody.model_validate({}), today=FRI)


def datetime_of(d):
    from datetime import datetime, time
    return datetime.combine(d, time())


def test_compare_rows_exclude_day_and_replay(s):
    seed(s, START)
    day = day_account(s)
    rep = create_account(s, "Replay", kind="REPLAY")
    s.commit()
    ids = {r["account_id"] if "account_id" in r else r.get("id") for r in
           compare_rows(s, include_all=True, today=FRI)}
    assert day.id not in ids and rep.id not in ids and 1 in ids



def test_delete_day_account_removes_day_rows(s):
    from datetime import datetime

    from invstr.accounts import delete_account
    from invstr.models import DayAccountSettings, DayEvent, DayOrder, DayReplay
    seed(s, START)
    day = day_account(s)
    ds = day_strategy(s)
    sym = symbol(s, "AAA")
    now = datetime(2026, 11, 20, 15)
    s.add(DayOrder(account_id=day.id, symbol_id=sym.id, side="BUY", shares=Decimal(1),
                   order_type="MARKET", placed_at=now, fill_after=now))
    s.add(DayEvent(ts=now, account_id=day.id, kind="INFO", text="x"))
    s.add(DayReplay(strategy_id=ds.id, account_id=day.id, days=5, start=FRI, end=MON))
    s.flush()
    delete_account(s, day.id)
    s.commit()
    for model in (DayOrder, DayEvent, DayReplay, DayAccountSettings):
        assert s.scalars(select(model)).all() == []


def test_pct_loss_cap(s):
    day = day_account(s)
    with pytest.raises(ValueError, match="at most 100"):
        update_day_settings(s, day.id, max_daily_loss_value=150, today=FRI)
    assert update_day_settings(
        s, day.id, max_daily_loss_kind="CAD", max_daily_loss_value=500, today=FRI
    ).max_daily_loss_value == Decimal(500)
