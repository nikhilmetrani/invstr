from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from invstr.accounts import get_account, update_account
from invstr.calendar import TORONTO
from invstr.models import Order, PlanEvent, PlanStep
from invstr.money import D
from invstr.paper import plans
from invstr.paper.orders import OrderRequest, place_order
from invstr.paper.plans import PlanBody, evaluate_plans
from tests.paper.helpers import FRI, MON, bar, cash_entry, hold, load_bars, symbol

EVENT = {"kind": "EVENT", "text": "Earnings beat"}


def _world(s, auto=True, price=50, ccy="CAD", cad="100000", **plan):
    update_account(s, 1, auto_trade=auto)
    cash_entry(s, "CAD", cad, kind="DEPOSIT")
    sym = symbol(s, "NVDA", ccy)
    load_bars(s, sym, [bar(FRI, price)])
    p = plans.create_plan(s, account_id=1, symbol_id=sym.id, today=FRI)
    return sym, p


def _save(s, p, trigger, kind="SHARES", amount="10", **top):
    plans.save_plan(s, p.id, PlanBody.model_validate(
        {**top, "steps": [{"amount_kind": kind, "amount": amount, "trigger": trigger}]}),
        today=FRI)
    return s.scalars(select(PlanStep).order_by(PlanStep.id)).all()[-1]


def _orders(s):
    return list(s.scalars(select(Order).order_by(Order.id)))


@pytest.mark.parametrize("op,value,ready", [("above", "49", True), ("above", "50", False),
                                            ("below", "51", True), ("below", "50", False)])
def test_price_trigger_uses_day_close(s, op, value, ready):
    _, p = _world(s, auto=False)
    st = _save(s, p, {"kind": "PRICE", "op": op, "value": value})
    assert evaluate_plans(s, FRI, account_id=1) == []
    assert st.status == ("READY" if ready else "WAITING")
    assert st.ready_on == (FRI if ready else None)


def test_price_needs_the_bar_of_day_d(s):
    _, p = _world(s, auto=False)
    st = _save(s, p, {"kind": "PRICE", "op": "above", "value": "1"})
    evaluate_plans(s, MON, account_id=1)  # no bar on MON
    assert st.status == "WAITING"


def test_rules_trigger_days_since_low(s):
    update_account(s, 1, auto_trade=False)
    sym = symbol(s, "NVDA")
    days = [FRI - timedelta(days=i) for i in range(30, -1, -1)]
    prices = [60 + i for i in range(15)] + [74 - 2 * i for i in range(16)]  # rises, then new lows
    load_bars(s, sym, [bar(d, px) for d, px in zip(days, prices, strict=True)])
    p = plans.create_plan(s, account_id=1, symbol_id=sym.id, today=FRI)
    cond = {"left": {"kind": "indicator", "indicator": "days_since_low", "params": {"period": 20}},
            "op": "below", "right": {"kind": "number", "value": 1}}
    st = _save(s, p, {"kind": "RULES", "conditions": [cond]})
    evaluate_plans(s, FRI - timedelta(days=20), account_id=1)
    assert st.status == "WAITING"  # the 20-day low is long ago
    evaluate_plans(s, FRI, account_id=1)
    assert st.status == "READY"


def test_date_trigger_and_event_untouched(s):
    _, p = _world(s, auto=False)
    plans.save_plan(s, p.id, PlanBody.model_validate({"steps": [
        {"amount_kind": "SHARES", "amount": "1", "trigger": {"kind": "DATE", "on": "2026-11-21"}},
        {"amount_kind": "SHARES", "amount": "1", "trigger": EVENT},
    ]}), today=FRI)
    a, b = s.scalars(select(PlanStep).order_by(PlanStep.id)).all()
    evaluate_plans(s, FRI, account_id=1)
    assert a.status == "WAITING"
    evaluate_plans(s, MON, account_id=1)
    assert a.status == "READY" and b.status == "WAITING"


def test_auto_account_orders_ready_step_with_plan_stop(s):
    _, p = _world(s)
    st = _save(s, p, {"kind": "PRICE", "op": "above", "value": "40"}, exit_price="42")
    assert evaluate_plans(s, FRI, account_id=1) == []
    (o,) = _orders(s)
    assert (o.side, o.shares, o.order_type, o.tif) == ("BUY", D("10"), "MARKET", "DAY")
    assert (o.stop_mode, o.stop_value, o.plan_step_id) == ("PRICE", D("42"), st.id)
    assert st.status == "ORDERED" and st.order_id == o.id and o.fill_on == MON
    assert [e.kind for e in s.scalars(select(PlanEvent).order_by(PlanEvent.id))][-2:] == [
        "STEP_READY", "STEP_ORDERED"]
    assert evaluate_plans(s, FRI, account_id=1) == []  # rerun places nothing twice
    assert len(_orders(s)) == 1


def test_without_exit_price_uses_account_default_stop(s):
    _, p = _world(s)
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"})
    evaluate_plans(s, FRI, account_id=1)
    (o,) = _orders(s)
    assert o.stop_mode == "PCT" and o.stop_value == D("10")


def test_cad_amount_becomes_whole_shares(s):
    _, p = _world(s, price=50)
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, kind="CAD", amount="1000.50")
    evaluate_plans(s, FRI, account_id=1)
    assert _orders(s)[0].shares == D("20")


def test_usd_cad_amount_uses_fx(s):
    from invstr.models import FxRate
    s.add(FxRate(date=FRI, usd_cad=D("1.25"), source="t"))
    _, p = _world(s, price=50, ccy="USD")
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, kind="CAD", amount="1250")
    evaluate_plans(s, FRI, account_id=1)
    assert _orders(s)[0].shares == D("20")


def test_shares_cut_to_cap_room(s):
    sym, p = _world(s, price=50)
    hold(s, sym, 10, "50")  # value 500
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, amount="100", max_value_cad="600")
    evaluate_plans(s, FRI, account_id=1)
    assert _orders(s)[0].shares == D("2")  # room 100 / 50


def test_cap_cut_is_whole_shares_and_typed_shares_within_room_stay(s):
    sym, p = _world(s, price=50)
    hold(s, sym, 10, "50")  # value 500
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, amount="5", max_value_cad="620")
    evaluate_plans(s, FRI, account_id=1)
    assert _orders(s)[0].shares == D("2")  # room 120 / 50 = 2.4, cut to a whole share


def test_typed_fractional_shares_within_room_are_kept(s):
    sym, p = _world(s, price=50)
    hold(s, sym, 10, "50")
    _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, amount="1.5", max_value_cad="620")
    evaluate_plans(s, FRI, account_id=1)
    assert _orders(s)[0].shares == D("1.5")


def test_zero_room_stays_ready_with_note(s):
    sym, p = _world(s, price=50)
    hold(s, sym, 10, "50")
    st = _save(s, p, {"kind": "DATE", "on": "2026-11-20"}, max_value_cad="500")
    notes = evaluate_plans(s, FRI, account_id=1)
    assert notes == [f"plan ({get_account(s, 1).name}): NVDA step 1 waits — cap reached"]
    assert st.status == "READY" and _orders(s) == []


def test_two_ready_steps_share_the_room(s):
    _, p = _world(s, price=50)
    plans.save_plan(s, p.id, PlanBody.model_validate({"max_value_cad": "500", "steps": [
        {"amount_kind": "SHARES", "amount": "8", "trigger": {"kind": "DATE", "on": "2026-11-20"}},
        {"amount_kind": "SHARES", "amount": "8", "trigger": {"kind": "DATE", "on": "2026-11-20"}},
    ]}), today=FRI)
    notes = evaluate_plans(s, FRI, account_id=1)
    assert [o.shares for o in _orders(s)] == [D("8"), D("2")] and notes == []


def test_filled_order_makes_step_done_and_expired_reverts(s):
    _, p = _world(s)
    st = _save(s, p, {"kind": "DATE", "on": "2026-11-20"})
    evaluate_plans(s, FRI, account_id=1)
    o = _orders(s)[0]
    o.status = "EXPIRED"
    update_account(s, 1, auto_trade=False)
    evaluate_plans(s, MON, account_id=1)
    assert st.status == "READY" and st.order_id is None
    update_account(s, 1, auto_trade=True)
    evaluate_plans(s, MON, account_id=1)
    assert st.status == "ORDERED"
    _orders(s)[1].status = "FILLED"
    assert evaluate_plans(s, MON, account_id=1) == []
    assert st.status == "DONE" and len(_orders(s)) == 2


def test_manual_account_leaves_ready_alone(s):
    _, p = _world(s, auto=False)
    st = _save(s, p, {"kind": "DATE", "on": "2026-11-20"})
    evaluate_plans(s, FRI, account_id=1)
    evaluate_plans(s, MON, account_id=1)
    assert st.status == "READY" and _orders(s) == []


def test_place_order_with_plan_step(s):
    sym, p = _world(s, auto=False)
    st = _save(s, p, EVENT)
    now = datetime(2026, 11, 20, 12, tzinfo=TORONTO)
    with pytest.raises(ValueError, match="not ready"):
        place_order(s, OrderRequest("BUY", sym.id, D("1"), plan_step_id=st.id), account_id=1, now=now)
    plans.tick_event(s, p.id, st.id, today=FRI)
    other = symbol(s, "OTHR")
    with pytest.raises(ValueError, match="different stock"):
        place_order(s, OrderRequest("BUY", other.id, D("1"), plan_step_id=st.id),
                    account_id=1, now=now)
    with pytest.raises(ValueError, match="only for BUY"):
        OrderRequest("SELL", sym.id, D("1"), position_id=1, plan_step_id=st.id)
    o = place_order(s, OrderRequest("BUY", sym.id, D("1"), plan_step_id=st.id),
                    account_id=1, now=now)
    assert st.status == "ORDERED" and st.order_id == o.id and o.plan_step_id == st.id
    with pytest.raises(ValueError, match="not ready"):
        place_order(s, OrderRequest("BUY", sym.id, D("1"), plan_step_id=st.id),
                    account_id=1, now=now)


def test_bad_trigger_json_is_noted_and_does_not_abort(s):
    _, p = _world(s, auto=False)
    good = _save(s, p, {"kind": "PRICE", "op": "above", "value": "1"})
    bad = PlanStep(plan_id=p.id, position=1, amount_kind="SHARES", amount=D("1"),
                   trigger={"kind": "PRICE", "op": "above"}, status="WAITING")  # no value
    s.add(bad)
    s.flush()
    notes = evaluate_plans(s, FRI, account_id=1)
    assert notes == ["plan (Paper account): NVDA step 2: trigger can't be checked"]
    assert bad.status == "WAITING" and good.status == "READY"


def test_zero_close_waits_instead_of_dividing(s):
    _, p = _world(s, price=0)
    st = _save(s, p, {"kind": "DATE", "on": "2026-01-01"}, kind="CAD", amount="500")
    notes = evaluate_plans(s, FRI, account_id=1)
    assert notes and "waits" in notes[0] and st.status == "READY" and _orders(s) == []


def _template_steps(s, held):
    from invstr.paper.plan_templates import plan_templates
    sym, _ = _world(s, price=50)
    hold(s, sym, held, "50")
    by = {t["key"]: t["body"] for t in plan_templates(s, account_id=1, symbol_id=sym.id, today=FRI)}
    return [(st["amount_kind"], st["amount"]) for st in by["confirmation"]["steps"]]


def test_template_steps_are_whole_shares(s):
    # a quarter of 10 shares is 2.5: rounded down to 2
    assert _template_steps(s, 10) == [("SHARES", "2"), ("SHARES", "2")]


def test_template_step_of_a_tiny_holding_falls_back_to_cad(s):
    # a quarter of 3 shares is under one whole share: the step is a CAD amount instead
    assert _template_steps(s, 3)[0][0] == "CAD"
