from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import create_account, delete_account
from invstr.models import (
    FxRate,
    HoldingPlan,
    Order,
    PlanEvent,
    PlanExit,
    PlanReview,
    PlanStep,
    Position,
    Trade,
)
from invstr.paper import plans
from invstr.paper.plans import PlanBody, PlanLocked
from tests.paper.helpers import FRI, MON, TUE, bar, hold, load_bars, symbol

EVENT = {"kind": "EVENT", "text": "Earnings beat"}


def body(**kw) -> PlanBody:
    return PlanBody.model_validate(kw)


def step(trigger=None, **kw):
    return {"amount_kind": "SHARES", "amount": "10", "trigger": trigger or EVENT, **kw}


def mk(s, ticker="AAA", ccy="CAD", account_id=1):
    sym = symbol(s, ticker, ccy)
    return sym, plans.create_plan(s, account_id=account_id, symbol_id=sym.id, today=FRI)


def test_create_and_duplicate(s):
    sym, plan = mk(s)
    assert plan.created_at.date() == FRI
    kinds = [e.kind for e in s.scalars(select(PlanEvent))]
    assert kinds == ["CREATED"]
    with pytest.raises(ValueError, match="already"):
        plans.create_plan(s, account_id=1, symbol_id=sym.id, today=FRI)
    with pytest.raises(LookupError):
        plans.create_plan(s, account_id=1, symbol_id=999, today=FRI)
    with pytest.raises(LookupError):
        plans.create_plan(s, account_id=99, symbol_id=sym.id, today=FRI)


def test_save_stores_everything_and_validates_trigger_kinds(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(
        max_value_cad="5000", max_loss_cad="800", exit_price="42.5",
        exits=[{"text": "Lost the contract"}],
        steps=[
            step({"kind": "PRICE", "op": "below", "value": "40"}),
            step({"kind": "DATE", "on": "2026-12-01"}, amount_kind="CAD", amount="500"),
            step({"kind": "RULES", "conditions": [{
                "left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
                "op": "below", "right": {"kind": "number", "value": 30}}]}),
            step(),
        ],
        reviews=[{"on": "2027-01-15", "note": "Check"}],
    ), today=FRI)
    s.expire_all()
    p = s.get(HoldingPlan, plan.id)
    assert (p.max_value_cad, p.max_loss_cad, p.exit_price) == (
        Decimal(5000), Decimal(800), Decimal("42.5"))
    steps = list(s.scalars(select(PlanStep).order_by(PlanStep.position)))
    assert [x.trigger["kind"] for x in steps] == ["PRICE", "DATE", "RULES", "EVENT"]
    assert [x.status for x in steps] == ["WAITING"] * 4
    assert steps[1].amount == Decimal(500) and steps[1].amount_kind == "CAD"
    assert s.scalar(select(PlanExit)).text == "Lost the contract"
    assert s.scalar(select(PlanReview)).on == date(2027, 1, 15)
    assert "EDITED" in [e.kind for e in s.scalars(select(PlanEvent))]


@pytest.mark.parametrize("kw", [
    {"exits": [{"text": f"t{i}"} for i in range(6)]},
    {"steps": [step() for _ in range(6)]},
    {"exits": [{"text": "  "}]},
    {"max_value_cad": "0"},
    {"max_loss_cad": "-1"},
    {"exit_price": "0"},
    {"steps": [step(amount="1.23456")]},
    {"steps": [step(amount="0")]},
    {"steps": [step({"kind": "WEEKLY"})]},
    {"steps": [step({"kind": "PRICE", "op": "sideways", "value": "5"})]},
    {"steps": [step({"kind": "RULES", "conditions": []})]},
    {"steps": [step({"kind": "RULES", "conditions": [{
        "left": {"kind": "indicator", "indicator": "rsi", "params": {}},
        "op": "below", "right": {"kind": "number", "value": 30}}]})]},
    {"steps": [step({"kind": "EVENT", "text": ""})]},
    {"steps": [step(amount_kind="LOTS")]},
    {"reviews": [{"on": "2026-12-01", "note": "n"}] * 6},
    {"exits": [{"text": "x" * 201}]},
    {"steps": [step({"kind": "EVENT", "text": "x" * 201})]},
    {"reviews": [{"on": "2026-12-01", "note": "x" * 201}]},
    {"steps": [step(amount_kind="CAD", amount="0.004")]},
])
def test_save_rejects_bad_input(s, kw):
    _, plan = mk(s)
    with pytest.raises(ValueError):
        plans.save_plan(s, plan.id, body(**kw), today=FRI)


def test_rules_condition_limit(s):
    cond = {"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
            "right": {"kind": "number", "value": 1}}
    with pytest.raises(ValueError):
        body(steps=[step({"kind": "RULES", "conditions": [cond] * 6})])


def test_save_unknown_plan(s):
    with pytest.raises(LookupError):
        plans.save_plan(s, 123, body(), today=FRI)


def test_exit_price_sets_stops_on_all_open_positions_of_account_and_symbol(s):
    sym, plan = mk(s)
    other = symbol(s, "BBB")
    s2 = create_account(s, "Second")
    a = hold(s, sym, 10, "50")
    imported = hold(s, sym, 5, "55")
    imported.source = "IMPORT"
    closed = hold(s, sym, 3, "50")
    closed.status, closed.stop_price = "CLOSED", Decimal(1)
    elsewhere = hold(s, sym, 10, "50", account_id=s2.id)
    different = hold(s, other, 10, "50")
    plans.save_plan(s, plan.id, body(exit_price="41.23456"), today=FRI)
    assert a.stop_price == imported.stop_price == Decimal("41.2346")
    assert closed.stop_price == Decimal(1)
    assert elsewhere.stop_price == Decimal("45.0000")
    assert different.stop_price == Decimal("45.0000")
    assert "EXIT_PRICE" in [e.kind for e in s.scalars(select(PlanEvent))]


def test_clearing_exit_price_leaves_stops(s):
    sym, plan = mk(s)
    pos = hold(s, sym, 10, "50")
    plans.save_plan(s, plan.id, body(exit_price="41"), today=FRI)
    plans.save_plan(s, plan.id, body(), today=FRI)
    assert pos.stop_price == Decimal("41.0000")
    assert plan.exit_price is None


def test_save_matches_by_id_and_replaces_the_rest(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(
        exits=[{"text": "a"}, {"text": "b"}], steps=[step(), step()]), today=FRI)
    e1, _e2 = s.scalars(select(PlanExit).order_by(PlanExit.position)).all()
    _st1, st2 = s.scalars(select(PlanStep).order_by(PlanStep.position)).all()
    plans.hit_exit(s, plan.id, e1.id, True, today=MON)
    plans.save_plan(s, plan.id, body(
        exits=[{"id": e1.id, "text": "a2"}, {"text": "c"}],
        steps=[{"id": st2.id, **step(amount="3")}]), today=MON)
    s.expire_all()
    exits = s.scalars(select(PlanExit).order_by(PlanExit.position)).all()
    assert [x.text for x in exits] == ["a2", "c"]
    assert exits[0].id == e1.id and exits[0].hit_on == MON
    steps = s.scalars(select(PlanStep)).all()
    assert [(x.id, x.amount) for x in steps] == [(st2.id, Decimal(3))]
    with pytest.raises(ValueError):
        plans.save_plan(s, plan.id, body(exits=[{"id": 9999, "text": "x"}]), today=MON)


def test_changing_a_ready_step_trigger_sends_it_back_to_waiting(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(steps=[step()]), today=FRI)
    st = s.scalar(select(PlanStep))
    plans.tick_event(s, plan.id, st.id, today=FRI)
    plans.save_plan(s, plan.id, body(steps=[
        {"id": st.id, **step({"kind": "EVENT", "text": "Other"})}]), today=MON)
    assert st.status == "WAITING" and st.ready_on is None


@pytest.mark.parametrize("status", ["ORDERED", "DONE"])
def test_ordered_or_done_step_is_locked(s, status):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(steps=[step()]), today=FRI)
    st = s.scalar(select(PlanStep))
    st.status = status
    s.flush()
    same = {"id": st.id, **step()}
    # unchanged is fine
    plans.save_plan(s, plan.id, body(steps=[same], max_loss_cad="5"), today=MON)
    with pytest.raises(PlanLocked):
        plans.save_plan(s, plan.id, body(steps=[{**same, "amount": "11"}]), today=MON)
    with pytest.raises(PlanLocked):
        plans.save_plan(s, plan.id, body(steps=[]), today=MON)
    with pytest.raises(PlanLocked):
        plans.skip_step(s, plan.id, st.id, today=MON)
    with pytest.raises(PlanLocked):
        plans.tick_event(s, plan.id, st.id, today=MON)
    assert PlanLocked.__mro__[1] is ValueError


def test_closed_review_is_locked(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(reviews=[{"on": "2026-12-01", "note": "n"}]), today=FRI)
    rv = s.scalar(select(PlanReview))
    plans.close_review(s, plan.id, rv.id, "kept it", today=MON)
    assert (rv.done_on, rv.outcome) == (MON, "kept it")
    same = {"id": rv.id, "on": "2026-12-01", "note": "n"}
    plans.save_plan(s, plan.id, body(reviews=[same]), today=MON)
    with pytest.raises(PlanLocked):
        plans.save_plan(s, plan.id, body(reviews=[{**same, "note": "changed"}]), today=MON)
    with pytest.raises(PlanLocked):
        plans.save_plan(s, plan.id, body(reviews=[]), today=MON)
    with pytest.raises(PlanLocked):
        plans.close_review(s, plan.id, rv.id, "again", today=MON)


def test_hit_skip_tick_and_events(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(
        exits=[{"text": "x"}],
        steps=[step(), step({"kind": "DATE", "on": "2026-12-01"})]), today=FRI)
    ex = s.scalar(select(PlanExit))
    st_ev, st_date = s.scalars(select(PlanStep).order_by(PlanStep.position)).all()
    plans.hit_exit(s, plan.id, ex.id, True, today=MON)
    assert ex.hit_on == MON
    plans.hit_exit(s, plan.id, ex.id, False, today=TUE)
    assert ex.hit_on is None
    plans.tick_event(s, plan.id, st_ev.id, today=MON)
    assert (st_ev.status, st_ev.ready_on) == ("READY", MON)
    with pytest.raises(ValueError):
        plans.tick_event(s, plan.id, st_date.id, today=MON)  # not an EVENT step
    plans.skip_step(s, plan.id, st_date.id, today=MON)
    assert st_date.status == "SKIPPED"
    kinds = [e.kind for e in s.scalars(select(PlanEvent).order_by(PlanEvent.id))]
    assert kinds == ["CREATED", "EDITED", "EXIT_HIT", "EXIT_UNHIT", "STEP_READY", "STEP_SKIPPED"]
    with pytest.raises(LookupError):
        plans.hit_exit(s, plan.id, 999, True, today=MON)
    with pytest.raises(LookupError):
        plans.skip_step(s, plan.id, 999, today=MON)
    with pytest.raises(LookupError):
        plans.close_review(s, plan.id, 999, "x", today=MON)


def test_exit_and_note_at_limit_ok_outcome_over_limit_rejected(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(exits=[{"text": "x" * 200}],
                                     reviews=[{"on": "2026-12-01", "note": "y" * 200}] * 5),
                    today=FRI)
    rv = s.scalar(select(PlanReview))
    with pytest.raises(ValueError):
        plans.close_review(s, plan.id, rv.id, "z" * 201, today=MON)
    plans.close_review(s, plan.id, rv.id, "z" * 200, today=MON)


def test_cad_step_amount_is_quantized_to_cents(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(steps=[step(amount_kind="CAD", amount="500.456")]), today=FRI)
    assert s.scalar(select(PlanStep)).amount == Decimal("500.46")


def test_hit_exit_repeat_is_a_noop(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(exits=[{"text": "x"}]), today=FRI)
    ex = s.scalar(select(PlanExit))
    plans.hit_exit(s, plan.id, ex.id, False, today=MON)
    plans.hit_exit(s, plan.id, ex.id, True, today=MON)
    plans.hit_exit(s, plan.id, ex.id, True, today=TUE)
    assert ex.hit_on == MON
    kinds = [e.kind for e in s.scalars(select(PlanEvent))]
    assert kinds.count("EXIT_HIT") == 1 and "EXIT_UNHIT" not in kinds


def test_figures_usd_no_position_no_rate(s):
    _, plan = mk(s, "UUU", "USD")
    plans.save_plan(s, plan.id, body(max_value_cad="2000", max_loss_cad="100"), today=FRI)
    f = plans.plan_figures(s, plan, FRI)
    assert (f.shares, f.value_cad, f.room_cad, f.loss_cad, f.suggested_exit) == (
        0, None, None, None, None)


def test_close_review_needs_outcome(s):
    _, plan = mk(s)
    plans.save_plan(s, plan.id, body(reviews=[{"on": "2026-12-01", "note": "n"}]), today=FRI)
    with pytest.raises(ValueError):
        plans.close_review(s, plan.id, s.scalar(select(PlanReview)).id, "  ", today=MON)


def rate(s, value="1.40", on=FRI):
    s.add(FxRate(date=on, usd_cad=Decimal(value), source="t"))
    s.flush()


def test_figures_cad_holding(s):
    sym, plan = mk(s)
    load_bars(s, sym, [bar(FRI, 40.0)])
    hold(s, sym, 60, "50")
    hold(s, sym, 40, "50")
    plans.save_plan(s, plan.id, body(max_value_cad="6000", max_loss_cad="1500"), today=FRI)
    f = plans.plan_figures(s, plan, FRI)
    assert (f.shares, f.avg_cost, f.currency) == (Decimal(100), Decimal("50.0000"), "CAD")
    assert f.value_cad == Decimal("4000.00")
    assert f.room_cad == Decimal("2000.00")
    assert f.loss_cad == Decimal("1000.00")
    assert f.suggested_exit == Decimal("35.0000")


def test_figures_usd_holding_with_realized_loss(s):
    sym, plan = mk(s, "UUU", "USD")
    rate(s, "1.50")
    load_bars(s, sym, [bar(FRI, 80.0)])
    hold(s, sym, 10, "100")
    # a loss realized after the plan was created, and one before (ignored)
    gone = hold(s, sym, 1, "10")
    gone.status = "CLOSED"
    for d, pnl in ((date(2026, 11, 1), "-500"), (FRI, "-20"), (MON, "5")):
        s.add(Trade(position_id=gone.id, side="SELL", shares=1, price="1", currency="USD",
                    fill_date=d, reason="MANUAL", realized_pnl=Decimal(pnl), fx_rate=Decimal("1.40")))
    s.add(Trade(position_id=gone.id, side="BUY", shares=1, price="1", currency="USD",
                fill_date=FRI, reason="MANUAL", realized_pnl=Decimal(-99), fx_rate=Decimal(1)))
    s.flush()
    plans.save_plan(s, plan.id, body(max_value_cad="2000", max_loss_cad="1000"), today=FRI)
    f = plans.plan_figures(s, plan, FRI)
    assert f.currency == "USD" and f.avg_cost == Decimal("100.0000")
    assert f.value_cad == Decimal("1200.00")          # 10 x 80 x 1.50
    assert f.room_cad == Decimal("800.00")
    # unrealized 1500 - 1200 = 300, plus realized 20 x 1.40 = 28 (gain on MON doesn't refill)
    assert f.loss_cad == Decimal("328.00")
    # (1500 + 28 - 1000) / (10 x 1.50) = 35.2
    assert f.suggested_exit == Decimal("35.2000")


def test_figures_room_never_negative_and_nones(s):
    sym, plan = mk(s)
    f = plans.plan_figures(s, plan, FRI)
    assert (f.shares, f.value_cad, f.room_cad, f.suggested_exit) == (0, Decimal("0.00"), None, None)
    load_bars(s, sym, [bar(FRI, 100.0)])
    hold(s, sym, 10, "100")
    plans.save_plan(s, plan.id, body(max_value_cad="500"), today=FRI)
    f = plans.plan_figures(s, plan, FRI)
    assert f.room_cad == Decimal("0.00")
    assert f.suggested_exit is None  # no max loss


def test_figures_usd_without_rate(s):
    sym, plan = mk(s, "UUU", "USD")
    hold(s, sym, 10, "100")
    plans.save_plan(s, plan.id, body(max_value_cad="2000", max_loss_cad="100"), today=FRI)
    f = plans.plan_figures(s, plan, FRI)
    assert (f.value_cad, f.room_cad, f.loss_cad, f.suggested_exit) == (None, None, None, None)
    assert f.shares == 10


def test_figures_ignore_other_accounts(s):
    sym, plan = mk(s)
    s2 = create_account(s, "Second")
    hold(s, sym, 10, "50", account_id=s2.id)
    assert plans.plan_figures(s, plan, FRI).shares == 0


def test_attention(s):
    sym, plan = mk(s)
    plans.save_plan(s, plan.id, body(
        exits=[{"text": "Thesis broke"}, {"text": "untouched"}],
        steps=[step(), step()],
        reviews=[{"on": "2026-11-20", "note": "due"}, {"on": "2026-12-25", "note": "later"}]),
        today=FRI)
    ex, _ = s.scalars(select(PlanExit).order_by(PlanExit.position)).all()
    st, _ = s.scalars(select(PlanStep).order_by(PlanStep.position)).all()
    plans.hit_exit(s, plan.id, ex.id, True, today=FRI)
    plans.tick_event(s, plan.id, st.id, today=FRI)
    # no open shares: the ticked exit is not offered
    got = plans.attention(s, 1, MON)
    assert sorted(a["kind"] for a in got) == ["REVIEW", "STEP"]
    hold(s, sym, 10, "50")
    got = plans.attention(s, 1, MON)
    assert sorted(a["kind"] for a in got) == ["EXIT", "REVIEW", "STEP"]
    for a in got:
        assert a["plan_id"] == plan.id and a["symbol_id"] == sym.id and a["ticker"] == "AAA"
    assert next(a for a in got if a["kind"] == "EXIT")["text"] == "Thesis broke"
    assert next(a for a in got if a["kind"] == "REVIEW")["note"] == "due"
    assert plans.attention(s, 2, MON) == []


def test_delete_plan_with_order_pointing_at_step(s):
    sym, plan = mk(s)
    plans.save_plan(s, plan.id, body(exits=[{"text": "x"}], steps=[step()],
                                     reviews=[{"on": "2026-12-01", "note": "n"}]), today=FRI)
    st = s.scalar(select(PlanStep))
    order = Order(account_id=1, symbol_id=sym.id, side="BUY", shares=Decimal(1), fill_on=MON,
                  plan_step_id=st.id)
    s.add(order)
    s.flush()
    st.order_id, st.status = order.id, "ORDERED"
    s.flush()
    plans.delete_plan(s, plan.id)
    s.expire_all()
    assert s.get(Order, order.id).plan_step_id is None
    for model in (HoldingPlan, PlanExit, PlanStep, PlanReview, PlanEvent):
        assert s.scalar(select(model)) is None
    with pytest.raises(LookupError):
        plans.delete_plan(s, plan.id)


def test_delete_account_removes_its_plans_only(s):
    s2 = create_account(s, "Second")
    sym, mine = mk(s, account_id=s2.id)
    plans.create_plan(s, account_id=1, symbol_id=sym.id, today=FRI)
    plans.save_plan(s, mine.id, body(exits=[{"text": "x"}], steps=[step()]), today=FRI)
    st = s.scalar(select(PlanStep))
    order = Order(account_id=s2.id, symbol_id=sym.id, side="BUY", shares=Decimal(1), fill_on=MON,
                  plan_step_id=st.id)
    s.add(order)
    s.flush()
    st.order_id = order.id
    s.flush()
    delete_account(s, s2.id)
    assert [p.account_id for p in s.scalars(select(HoldingPlan))] == [1]
    assert s.scalar(select(PlanStep)) is None
    assert s.scalar(select(Position)) is None


def test_save_removes_a_step_whose_cancelled_order_reverted_it(s):
    sym, plan = mk(s)
    plans.save_plan(s, plan.id, body(steps=[step()]), today=FRI)
    st = s.scalar(select(PlanStep))
    order = Order(account_id=1, symbol_id=sym.id, side="BUY", shares=Decimal(1), fill_on=MON,
                  plan_step_id=st.id, status="CANCELLED")
    s.add(order)
    s.flush()
    st.order_id, st.status = order.id, "ORDERED"
    s.flush()
    plans.evaluate_plans(s, FRI, account_id=1)
    assert st.status == "READY"
    plans.save_plan(s, plan.id, body(), today=FRI)
    s.expire_all()
    assert s.scalar(select(PlanStep)) is None
    assert s.get(Order, order.id).plan_step_id is None


def test_exit_price_must_be_below_last_close(s):
    sym, plan = mk(s)
    load_bars(s, sym, [bar(FRI, 50)])
    for bad in ("50", "51"):
        with pytest.raises(ValueError, match="below the last close"):
            plans.save_plan(s, plan.id, body(exit_price=bad), today=FRI)
    plans.save_plan(s, plan.id, body(exit_price="49.99"), today=FRI)
    assert plan.exit_price == Decimal("49.99")
    # unchanged exit price is not re-checked (the stock may have dropped below it since)
    load_bars(s, sym, [bar(MON, 40)])
    plans.save_plan(s, plan.id, body(exit_price="49.99"), today=MON)


def test_unknown_field_is_rejected():
    with pytest.raises(ValueError):
        plans.parse_body({"exit_prize": "5"})
    with pytest.raises(ValueError):
        plans.parse_body({"steps": [{"amount_kind": "SHARES", "amount": "1", "trigger": EVENT,
                                     "bogus": 1}]})
