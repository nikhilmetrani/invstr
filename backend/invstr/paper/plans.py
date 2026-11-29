"""Holding plans: caps, a hard exit price, thesis exits, add steps and reviews for one stock.

Engine-style: functions `flush`, callers `commit`. `ValueError` is bad input, `LookupError` an
unknown id, `PlanLocked` a change to a step that is ORDERED/DONE or to a closed review.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr.accounts import get_account
from invstr.calendar import RUN_TIME, TORONTO
from invstr.data.store import bar_on, get_frame, last_close_on_or_before
from invstr.direction import LONG
from invstr.models import (
    Account,
    HoldingPlan,
    Order,
    PlanEvent,
    PlanExit,
    PlanReview,
    PlanStep,
    Position,
    Symbol,
    Trade,
)
from invstr.money import cash, is_qty, px, whole
from invstr.paper.valuation import fx_on_or_before, holdings_value_cad
from invstr.strategy.rules import Condition, condition_mask

log = logging.getLogger(__name__)

MAX_EXITS = 5
MAX_STEPS = 5
MAX_REVIEWS = 5
MAX_TEXT = 200
LOCKED_STEP = ("ORDERED", "DONE")


class PlanLocked(ValueError):
    """The change touches a step already ordered/done or a closed review."""


def _text(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("text can't be empty")
    return v


class PriceTrigger(BaseModel):
    kind: Literal["PRICE"]
    op: Literal["above", "below"]
    value: Decimal = Field(gt=0, allow_inf_nan=False)


class RulesTrigger(BaseModel):
    kind: Literal["RULES"]
    conditions: list[Condition] = Field(min_length=1, max_length=5)


class DateTrigger(BaseModel):
    kind: Literal["DATE"]
    on: date


class EventTrigger(BaseModel):
    kind: Literal["EVENT"]
    text: str = Field(max_length=MAX_TEXT)

    _clean = field_validator("text")(_text)


Trigger = Annotated[PriceTrigger | RulesTrigger | DateTrigger | EventTrigger,
                    Field(discriminator="kind")]
_TRIGGER = TypeAdapter(Trigger)


class ExitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    text: str = Field(max_length=MAX_TEXT)

    _clean = field_validator("text")(_text)


class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    amount_kind: Literal["SHARES", "CAD"]
    amount: Decimal = Field(gt=0, allow_inf_nan=False)
    trigger: Trigger

    @field_validator("amount")
    @classmethod
    def _amount(cls, v, info):
        if info.data.get("amount_kind") == "SHARES":
            if not is_qty(v):
                raise ValueError("shares take at most 4 decimal places")
        elif cash(v) <= 0:
            raise ValueError("amount rounds to zero")
        else:
            v = cash(v)
        return v


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    on: date
    note: str = Field(default="", max_length=MAX_TEXT)


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_value_cad: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_loss_cad: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    exit_price: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    exits: list[ExitIn] = Field(default_factory=list, max_length=MAX_EXITS)
    steps: list[StepIn] = Field(default_factory=list, max_length=MAX_STEPS)
    reviews: list[ReviewIn] = Field(default_factory=list, max_length=MAX_REVIEWS)


def parse_body(data: dict) -> PlanBody:
    """PlanBody.model_validate, with pydantic errors turned into ValueError."""
    try:
        return PlanBody.model_validate(data)
    except ValidationError as e:
        raise ValueError(str(e)) from e


def _get_plan(s: Session, plan_id: int) -> HoldingPlan:
    plan = s.get(HoldingPlan, plan_id)
    if plan is None:
        raise LookupError(f"plan {plan_id} not found")
    return plan


def _log(s: Session, plan_id: int, today: date, kind: str, text: str = "") -> None:
    s.add(PlanEvent(plan_id=plan_id, date=today, kind=kind, text=text))


def log_claude(s: Session, plan: HoldingPlan, reason: str, *, today: date) -> None:
    """Record that Claude changed the plan, with its reason."""
    if len(reason) > MAX_TEXT:
        raise ValueError(f"reason can be at most {MAX_TEXT} characters")
    _log(s, plan.id, today, "CLAUDE", reason)


def create_plan(s: Session, *, account_id: int, symbol_id: int, today: date) -> HoldingPlan:
    acc = s.get(Account, account_id)
    if acc is None:
        raise LookupError(f"account {account_id} not found")
    if acc.kind != "INVESTING":
        raise ValueError("holding plans are not available for a day-trading account")
    if s.get(Symbol, symbol_id) is None:
        raise LookupError(f"symbol {symbol_id} not found")
    if s.scalar(select(HoldingPlan.id).where(HoldingPlan.account_id == account_id,
                                             HoldingPlan.symbol_id == symbol_id)) is not None:
        raise ValueError("a plan for this stock already exists in this account")
    plan = HoldingPlan(account_id=account_id, symbol_id=symbol_id,
                       created_at=datetime.combine(today, time()))
    s.add(plan)
    s.flush()
    _log(s, plan.id, today, "CREATED")
    s.flush()
    return plan


def _owned(rows, ids: list[int | None], what: str) -> dict[int, object]:
    by_id = {r.id: r for r in rows}
    for i in ids:
        if i is not None and i not in by_id:
            raise ValueError(f"unknown {what} id {i}")
    return by_id


def save_plan(s: Session, plan_id: int, body: PlanBody, *, today: date) -> HoldingPlan:
    """Replace the plan's fields and exits/steps/reviews with the editor's.

    Existing items are matched by id; the rest are dropped. ORDERED/DONE steps and closed
    reviews must come back unchanged (PlanLocked otherwise). A changed exit price is pushed to
    the stop of every OPEN position of that stock in the account.
    """
    plan = _get_plan(s, plan_id)
    if s.get(Account, plan.account_id).kind != "INVESTING":
        raise ValueError("holding plans are not available for a day-trading account")
    exits = list(s.scalars(select(PlanExit).where(PlanExit.plan_id == plan_id)))
    steps = list(s.scalars(select(PlanStep).where(PlanStep.plan_id == plan_id)))
    reviews = list(s.scalars(select(PlanReview).where(PlanReview.plan_id == plan_id)))
    exit_by = _owned(exits, [x.id for x in body.exits], "exit")
    step_by = _owned(steps, [x.id for x in body.steps], "step")
    review_by = _owned(reviews, [x.id for x in body.reviews], "review")

    # Validate everything locked before touching a row.
    kept_steps = {x.id for x in body.steps if x.id is not None}
    for st in steps:
        if st.status in LOCKED_STEP and st.id not in kept_steps:
            raise PlanLocked(f"step {st.position + 1} is {st.status.lower()} and can't be removed")
    for x in body.steps:
        st = step_by.get(x.id)
        if st is not None and st.status in LOCKED_STEP and (
                (st.amount_kind, st.amount, _TRIGGER.validate_python(st.trigger))
                != (x.amount_kind, x.amount, x.trigger)):
            raise PlanLocked(f"step {st.position + 1} is {st.status.lower()} and can't be changed")
    kept_reviews = {x.id for x in body.reviews if x.id is not None}
    for rv in reviews:
        if rv.done_on is not None and rv.id not in kept_reviews:
            raise PlanLocked("a closed review can't be removed")
    for x in body.reviews:
        rv = review_by.get(x.id)
        if rv is not None and rv.done_on is not None and (rv.on, rv.note) != (x.on, x.note):
            raise PlanLocked("a closed review can't be changed")

    old_exit_price = plan.exit_price
    new_exit_price = None if body.exit_price is None else px(body.exit_price)
    if new_exit_price is not None and new_exit_price != old_exit_price:
        bar = last_close_on_or_before(s, plan.symbol_id, today)
        if bar is not None and new_exit_price >= px(bar.close):
            raise ValueError("exit price must be below the last close")
    plan.max_value_cad = None if body.max_value_cad is None else cash(body.max_value_cad)
    plan.max_loss_cad = None if body.max_loss_cad is None else cash(body.max_loss_cad)
    plan.exit_price = new_exit_price

    for i, x in enumerate(body.exits):
        row = exit_by.get(x.id)
        if row is None:
            s.add(PlanExit(plan_id=plan_id, position=i, text=x.text))
        else:
            row.position, row.text = i, x.text
    for row in exits:
        if row.id not in {x.id for x in body.exits}:
            s.delete(row)

    for i, x in enumerate(body.steps):
        trigger = x.trigger.model_dump(mode="json")
        row = step_by.get(x.id)
        if row is None:
            s.add(PlanStep(plan_id=plan_id, position=i, amount_kind=x.amount_kind,
                           amount=x.amount, trigger=trigger, status="WAITING"))
            continue
        row.position = i
        if row.status in LOCKED_STEP:
            continue
        changed = (row.amount_kind, row.amount, _TRIGGER.validate_python(row.trigger)) != (
            x.amount_kind, x.amount, x.trigger)
        row.amount_kind, row.amount, row.trigger = x.amount_kind, x.amount, trigger
        if changed and row.status == "READY":
            row.status, row.ready_on = "WAITING", None
            _log(s, plan_id, today, "STEP_REVERTED", f"Step {i + 1} edited")
    dropped = [row for row in steps if row.id not in kept_steps]
    if dropped:  # a cancelled/expired order may still point at a step being removed
        s.execute(update(Order).where(Order.plan_step_id.in_([r.id for r in dropped]))
                  .values(plan_step_id=None))
    for row in dropped:
        s.delete(row)

    for x in body.reviews:
        row = review_by.get(x.id)
        if row is None:
            s.add(PlanReview(plan_id=plan_id, on=x.on, note=x.note))
        elif row.done_on is None:
            row.on, row.note = x.on, x.note
    for row in reviews:
        if row.id not in kept_reviews:
            s.delete(row)

    _log(s, plan_id, today, "EDITED")
    if plan.exit_price is not None and plan.exit_price != old_exit_price:
        for pos in s.scalars(select(Position).where(
                Position.account_id == plan.account_id, Position.symbol_id == plan.symbol_id,
                Position.status == "OPEN", Position.direction == LONG)):
            pos.stop_price = plan.exit_price
        _log(s, plan_id, today, "EXIT_PRICE", f"Exit price set to {plan.exit_price}")
    s.flush()
    return plan


def delete_plan(s: Session, plan_id: int) -> None:
    """Delete a plan, its history and children; orders that came from its steps stay."""
    _get_plan(s, plan_id)
    step_ids = select(PlanStep.id).where(PlanStep.plan_id == plan_id)
    s.execute(update(Order).where(Order.plan_step_id.in_(step_ids)).values(plan_step_id=None))
    for model in (PlanEvent, PlanReview, PlanStep, PlanExit):
        s.execute(delete(model).where(model.plan_id == plan_id))
    s.execute(delete(HoldingPlan).where(HoldingPlan.id == plan_id))
    s.flush()


def _child(s: Session, model, plan_id: int, child_id: int):
    row = s.get(model, child_id)
    if row is None or row.plan_id != plan_id:
        raise LookupError(f"{model.__tablename__} {child_id} not found in plan {plan_id}")
    return row


def hit_exit(s: Session, plan_id: int, exit_id: int, hit: bool, *, today: date) -> PlanExit:
    ex = _child(s, PlanExit, _get_plan(s, plan_id).id, exit_id)
    if (ex.hit_on is not None) != hit:
        ex.hit_on = today if hit else None
        _log(s, plan_id, today, "EXIT_HIT" if hit else "EXIT_UNHIT", ex.text)
        s.flush()
    return ex


def tick_event(s: Session, plan_id: int, step_id: int, *, today: date) -> PlanStep:
    st = _child(s, PlanStep, _get_plan(s, plan_id).id, step_id)
    if st.status in LOCKED_STEP:
        raise PlanLocked(f"step is {st.status.lower()}")
    if st.trigger.get("kind") != "EVENT":
        raise ValueError("only an event step is ticked")
    if st.status == "SKIPPED":
        raise ValueError("step was skipped")
    if st.status == "WAITING":
        st.status, st.ready_on = "READY", today
        _log(s, plan_id, today, "STEP_READY", f"Step {st.position + 1}: {st.trigger.get('text', '')}")
        s.flush()
    return st


def skip_step(s: Session, plan_id: int, step_id: int, *, today: date) -> PlanStep:
    st = _child(s, PlanStep, _get_plan(s, plan_id).id, step_id)
    if st.status in LOCKED_STEP:
        raise PlanLocked(f"step is {st.status.lower()}")
    if st.status != "SKIPPED":
        st.status = "SKIPPED"
        _log(s, plan_id, today, "STEP_SKIPPED", f"Step {st.position + 1}")
        s.flush()
    return st


def close_review(s: Session, plan_id: int, review_id: int, outcome: str, *,
                 today: date) -> PlanReview:
    rv = _child(s, PlanReview, _get_plan(s, plan_id).id, review_id)
    if rv.done_on is not None:
        raise PlanLocked("review is already closed")
    outcome = outcome.strip()
    if not outcome:
        raise ValueError("outcome can't be empty")
    if len(outcome) > MAX_TEXT:
        raise ValueError(f"outcome is limited to {MAX_TEXT} characters")
    rv.done_on, rv.outcome = today, outcome
    _log(s, plan_id, today, "REVIEW_CLOSED", outcome)
    s.flush()
    return rv


@dataclass
class PlanFigures:
    shares: Decimal
    avg_cost: Decimal | None
    currency: str
    value_cad: Decimal | None
    room_cad: Decimal | None
    loss_cad: Decimal | None
    suggested_exit: Decimal | None


def _open_positions(s: Session, account_id: int, symbol_id: int) -> list[Position]:
    """The OPEN long positions: plans are long only and never read shorts."""
    return list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN", Position.direction == LONG).order_by(Position.id)))


def plan_figures(s: Session, plan: HoldingPlan, today: date) -> PlanFigures:
    """Value, room, loss so far and suggested exit, per spec 3.1.

    Loss so far = cost of open positions - market value + realized losses of SELL trades since
    the plan was created (gains don't refill it), in CAD at today's rate (trade rate for the
    realized part). Values are None when a USD stock has no stored rate. The suggested exit is
    the price at which the loss would reach `max_loss_cad` (None when it would not be positive).
    """
    symbol = s.get(Symbol, plan.symbol_id)
    positions = _open_positions(s, plan.account_id, plan.symbol_id)
    shares = sum((p.shares for p in positions), Decimal(0))
    cost = sum((p.shares * p.avg_cost for p in positions), Decimal(0))
    avg = px(cost / shares) if shares else None
    fx = fx_on_or_before(s, today)
    rate = None if fx is None else fx.rate
    usd = symbol.currency == "USD"
    figs = PlanFigures(shares, avg, symbol.currency, None, None, None, None)
    if usd and rate is None:
        return figs
    if not positions:
        figs.value_cad = Decimal("0.00")
    else:
        figs.value_cad = holdings_value_cad(
            s, [(p, p.shares, symbol.currency) for p in positions], today, rate)
    if figs.value_cad is None:
        return figs
    if plan.max_value_cad is not None:
        figs.room_cad = max(Decimal("0.00"), cash(plan.max_value_cad - figs.value_cad))
    mult = rate if usd else Decimal(1)
    realized = Decimal(0)
    for pnl, fx_rate in s.execute(
            select(Trade.realized_pnl, Trade.fx_rate)
            .join(Position, Position.id == Trade.position_id)
            .where(Position.account_id == plan.account_id, Position.symbol_id == plan.symbol_id,
                   Trade.side == "SELL", Trade.fill_date >= plan.created_at.date(),
                   Trade.realized_pnl.is_not(None))):
        if pnl < 0:
            realized += -pnl * fx_rate
    cost_cad = cost * mult
    figs.loss_cad = cash(cost_cad - figs.value_cad + realized)
    if shares and plan.max_loss_cad is not None:
        price = (cost_cad + realized - plan.max_loss_cad) / (shares * mult)
        if price > 0:
            figs.suggested_exit = px(price)
    return figs


def attention(s: Session, account_id: int, today: date) -> list[dict]:
    """What needs the owner: ticked thesis exits with shares to sell, READY steps, due reviews."""
    out: list[dict] = []
    rows = s.execute(
        select(HoldingPlan, Symbol.ticker).join(Symbol, Symbol.id == HoldingPlan.symbol_id)
        .where(HoldingPlan.account_id == account_id).order_by(HoldingPlan.id)).all()
    for plan, ticker in rows:
        base = {"plan_id": plan.id, "symbol_id": plan.symbol_id, "ticker": ticker}
        if _open_positions(s, account_id, plan.symbol_id):
            for ex in s.scalars(select(PlanExit).where(
                    PlanExit.plan_id == plan.id, PlanExit.hit_on.is_not(None))
                    .order_by(PlanExit.position)):
                out.append({"kind": "EXIT", **base, "exit_id": ex.id, "text": ex.text,
                            "hit_on": ex.hit_on})
        for st in s.scalars(select(PlanStep).where(
                PlanStep.plan_id == plan.id, PlanStep.status == "READY")
                .order_by(PlanStep.position)):
            out.append({"kind": "STEP", **base, "step_id": st.id, "position": st.position,
                        "amount_kind": st.amount_kind, "amount": st.amount,
                        "ready_on": st.ready_on})
        for rv in s.scalars(select(PlanReview).where(
                PlanReview.plan_id == plan.id, PlanReview.done_on.is_(None),
                PlanReview.on <= today).order_by(PlanReview.on)):
            out.append({"kind": "REVIEW", **base, "review_id": rv.id, "on": rv.on,
                        "note": rv.note})
    return out


# --- plan steps and orders ---------------------------------------------------------------


def step_for_order(s: Session, step_id: int, *, account_id: int, symbol_id: int) -> PlanStep:
    """The READY step a BUY ticket may carry, else ValueError."""
    st = s.get(PlanStep, step_id)
    plan = s.get(HoldingPlan, st.plan_id) if st is not None else None
    if st is None or plan is None or plan.account_id != account_id:
        raise ValueError(f"unknown plan step: {step_id}")
    if plan.symbol_id != symbol_id:
        raise ValueError("plan step is for a different stock")
    if st.status != "READY":
        raise ValueError(f"plan step is {st.status.lower()}, not ready")
    return st


def mark_ordered(s: Session, st: PlanStep, order: Order, today: date) -> None:
    st.status, st.order_id = "ORDERED", order.id
    order.plan_step_id = st.id
    _log(s, st.plan_id, today, "STEP_ORDERED", f"Step {st.position + 1}")


def _trigger_met(s: Session, plan: HoldingPlan, trigger: dict, d: date) -> bool:
    kind = trigger["kind"]
    if kind == "DATE":
        return date.fromisoformat(trigger["on"]) <= d
    if kind == "PRICE":
        b = bar_on(s, plan.symbol_id, d)
        if b is None:
            return False
        value = Decimal(str(trigger["value"]))
        close = Decimal(str(b.close))
        return close > value if trigger["op"] == "above" else close < value
    if kind == "RULES":
        df = get_frame(s, plan.symbol_id, d)
        if d not in df.index:
            return False
        parsed = _TRIGGER.validate_python(trigger)
        return all(bool(condition_mask(c, df).loc[d]) for c in parsed.conditions)
    return False  # EVENT: ticked by the owner


def _sync_ordered(s: Session, plan: HoldingPlan, steps: list[PlanStep], d: date) -> None:
    for st in steps:
        order = s.get(Order, st.order_id) if st.status == "ORDERED" and st.order_id else None
        if order is None:
            continue
        if order.status == "FILLED":
            st.status = "DONE"
            _log(s, plan.id, d, "STEP_DONE", f"Step {st.position + 1}")
        elif order.status in ("CANCELLED", "EXPIRED"):
            st.status, st.order_id = "READY", None
            _log(s, plan.id, d, "STEP_REVERTED",
                 f"Step {st.position + 1}: order {order.status.lower()}")


def _pending_buy_cad(s: Session, plan: HoldingPlan, price: Decimal, mult: Decimal) -> Decimal:
    total = Decimal(0)
    for o in s.scalars(select(Order).where(
            Order.account_id == plan.account_id, Order.symbol_id == plan.symbol_id,
            Order.side == "BUY", Order.status == "PENDING")):
        total += (o.limit_price if o.limit_price is not None else price) * o.shares * mult
    return total


def evaluate_plans(s: Session, d: date, *, account_id: int) -> list[str]:
    """The daily run's plan pass for market date `d` (spec 3.2); returns run-message notes.

    Syncs ORDERED steps with their orders, makes WAITING steps READY when their trigger holds on
    day `d`, and in an auto_trade account orders every READY step as a paper MARKET DAY buy cut
    to the cap room. Flushes; the caller commits. A refused order is noted and skipped.
    """
    from invstr.paper.orders import DuplicateOrder, OrderRequest, place_order

    account = get_account(s, account_id)
    now = datetime.combine(d, RUN_TIME, tzinfo=TORONTO)
    notes: list[str] = []
    fx = fx_on_or_before(s, d)
    for plan in s.scalars(select(HoldingPlan).where(HoldingPlan.account_id == account_id)
                          .order_by(HoldingPlan.id)):
        steps = list(s.scalars(select(PlanStep).where(PlanStep.plan_id == plan.id)
                               .order_by(PlanStep.position)))
        if not steps and not _open_positions(s, account_id, plan.symbol_id):
            continue
        _sync_ordered(s, plan, steps, d)
        for st in steps:
            if st.status != "WAITING":
                continue
            try:
                met = _trigger_met(s, plan, st.trigger, d)
            except Exception:  # a bad step must never abort the daily run
                log.exception("plan %s step %s: trigger can't be checked", plan.id, st.id)
                ticker = s.get(Symbol, plan.symbol_id).ticker
                notes.append(f"plan ({account.name}): {ticker} step {st.position + 1}: "
                             "trigger can't be checked")
                continue
            if met:
                st.status, st.ready_on = "READY", d
                _log(s, plan.id, d, "STEP_READY", f"Step {st.position + 1}")
        if not account.auto_trade:
            continue
        symbol = s.get(Symbol, plan.symbol_id)
        bar = last_close_on_or_before(s, plan.symbol_id, d)
        usd = symbol.currency == "USD"
        for st in steps:
            if st.status != "READY":
                continue
            label = f"plan ({account.name}): {symbol.ticker} step {st.position + 1}"
            if bar is None or (usd and fx is None) or Decimal(str(bar.close)) <= 0:
                notes.append(f"{label} waits — no price")
                continue
            price = Decimal(str(bar.close))
            mult = fx.rate if usd else Decimal(1)
            shares = (st.amount if st.amount_kind == "SHARES"
                      else whole(st.amount / (price * mult)))
            if plan.max_value_cad is not None:
                room = plan_figures(s, plan, d).room_cad
                room = Decimal(0) if room is None else max(
                    Decimal(0), room - _pending_buy_cad(s, plan, price, mult))
                shares = min(shares, whole(room / (price * mult)))
            if shares <= 0:
                notes.append(f"{label} waits — cap reached")
                continue
            req = OrderRequest(
                "BUY", plan.symbol_id, shares,
                stop_mode="PRICE" if plan.exit_price is not None else "PCT",
                stop_value=plan.exit_price)
            try:  # place_order raises before it adds anything, so a refusal leaves no trace
                order = place_order(s, req, account_id=account_id, now=now)
            except (ValueError, DuplicateOrder) as e:
                notes.append(f"{label} skipped: {e}")
                continue
            mark_ordered(s, st, order, d)
    s.flush()
    return notes
