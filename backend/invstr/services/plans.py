"""Holding-plan JSON, shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select

from invstr.models import HoldingPlan, PlanEvent, PlanExit, PlanReview, PlanStep, Symbol
from invstr.money import qty_str
from invstr.paper import plans


def plan_row(s, plan: HoldingPlan, today: date, items: list[dict]) -> dict:
    sym = s.get(Symbol, plan.symbol_id)
    pid = plan.id

    def rows(model, *order):
        return list(s.scalars(select(model).where(model.plan_id == pid).order_by(*order)))

    return {
        "id": pid, "account_id": plan.account_id, "symbol_id": plan.symbol_id,
        "ticker": sym.ticker, "name": sym.name, "currency": sym.currency,
        "max_value_cad": plan.max_value_cad, "max_loss_cad": plan.max_loss_cad,
        "exit_price": plan.exit_price, "created_at": plan.created_at,
        **_figures(plans.plan_figures(s, plan, today)),
        "exits": [{"id": x.id, "text": x.text, "hit_on": x.hit_on}
                  for x in rows(PlanExit, PlanExit.position, PlanExit.id)],
        "steps": [{"id": x.id, "amount_kind": x.amount_kind, "amount": x.amount,
                   "trigger": x.trigger, "status": x.status, "ready_on": x.ready_on,
                   "order_id": x.order_id}
                  for x in rows(PlanStep, PlanStep.position, PlanStep.id)],
        "reviews": [{"id": x.id, "on": x.on, "note": x.note, "done_on": x.done_on,
                     "outcome": x.outcome}
                    for x in rows(PlanReview, PlanReview.on, PlanReview.id)],
        "events": [{"id": x.id, "date": x.date, "kind": x.kind, "text": x.text}
                   for x in rows(PlanEvent, PlanEvent.id.desc())],
        "attention": [i for i in items if i["plan_id"] == pid],
    }


def _figures(f) -> dict:
    return {"shares": qty_str(f.shares), "avg_cost": f.avg_cost, "value_cad": f.value_cad,
            "room_cad": f.room_cad, "loss_cad": f.loss_cad, "suggested_exit": f.suggested_exit}
