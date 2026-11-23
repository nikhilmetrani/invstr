"""Holding plans: CRUD, the action endpoints and the plan JSON."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from invstr.api.deps import AccountDep, SessionDep, today_of
from invstr.api.schemas import jsonable
from invstr.models import (
    HoldingPlan,
)
from invstr.paper import plans
from invstr.paper.plan_templates import plan_templates
from invstr.services.plans import plan_row

router = APIRouter(prefix="/api/accounts/{account_id}/plans")


class CreateBody(BaseModel):
    symbol_id: int


class HitBody(BaseModel):
    hit: bool


class CloseBody(BaseModel):
    outcome: str


def _one(request: Request, s, account_id: int, plan_id: int) -> dict:
    plan = _owned(s, account_id, plan_id)
    today = today_of(request)
    return jsonable(plan_row(s, plan, today, plans.attention(s, account_id, today)))


def _owned(s, account_id: int, plan_id: int) -> HoldingPlan:
    plan = s.get(HoldingPlan, plan_id)
    if plan is None or plan.account_id != account_id:
        raise HTTPException(404, f"plan {plan_id} not found")
    return plan


def _run(s, fn):
    """Call `fn`, mapping engine errors to HTTP codes (rolling back); commit on success."""
    try:
        out = fn()
    except HTTPException:
        s.rollback()
        raise
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except plans.PlanLocked as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        s.rollback()
        raise HTTPException(409 if "already exists" in str(e) else 422, str(e)) from e
    s.commit()
    return out


@router.get("")
def list_plans(account_id: AccountDep, request: Request, s: SessionDep):
    today = today_of(request)
    items = plans.attention(s, account_id, today)
    found = s.scalars(select(HoldingPlan).where(HoldingPlan.account_id == account_id)
                      .order_by(HoldingPlan.id))
    return jsonable([plan_row(s, p, today, items) for p in found])


@router.get("/templates")
def templates(account_id: AccountDep, symbol_id: int, request: Request, s: SessionDep):
    """Ready-made plans filled in from this account's holding of the stock (not saved)."""
    try:
        return jsonable(plan_templates(s, account_id=account_id, symbol_id=symbol_id,
                                       today=today_of(request)))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/{plan_id}")
def get_plan(account_id: AccountDep, plan_id: int, request: Request, s: SessionDep):
    return _one(request, s, account_id, plan_id)


@router.post("", status_code=201)
def new_plan(account_id: AccountDep, body: CreateBody, request: Request, s: SessionDep):
    plan = _run(s, lambda: plans.create_plan(
        s, account_id=account_id, symbol_id=body.symbol_id, today=today_of(request)))
    return _one(request, s, account_id, plan.id)


@router.put("/{plan_id}")
def save(account_id: AccountDep, plan_id: int, body: dict, request: Request, s: SessionDep):
    def go():
        _owned(s, account_id, plan_id)
        plans.save_plan(s, plan_id, plans.parse_body(body), today=today_of(request))

    _run(s, go)
    return _one(request, s, account_id, plan_id)


@router.delete("/{plan_id}", status_code=204)
def remove(account_id: AccountDep, plan_id: int, s: SessionDep):
    def go():
        _owned(s, account_id, plan_id)
        plans.delete_plan(s, plan_id)

    _run(s, go)


def _act(request, s, account_id: int, plan_id: int, fn):
    def go():
        _owned(s, account_id, plan_id)
        fn(today_of(request))

    _run(s, go)
    return _one(request, s, account_id, plan_id)


@router.post("/{plan_id}/exits/{exit_id}/hit")
def hit(account_id: AccountDep, plan_id: int, exit_id: int, body: HitBody, request: Request,
        s: SessionDep):
    return _act(request, s, account_id, plan_id,
                lambda today: plans.hit_exit(s, plan_id, exit_id, body.hit, today=today))


@router.post("/{plan_id}/steps/{step_id}/event")
def event(account_id: AccountDep, plan_id: int, step_id: int, request: Request, s: SessionDep):
    return _act(request, s, account_id, plan_id,
                lambda today: plans.tick_event(s, plan_id, step_id, today=today))


@router.post("/{plan_id}/steps/{step_id}/skip")
def skip(account_id: AccountDep, plan_id: int, step_id: int, request: Request, s: SessionDep):
    return _act(request, s, account_id, plan_id,
                lambda today: plans.skip_step(s, plan_id, step_id, today=today))


@router.post("/{plan_id}/reviews/{review_id}/close")
def close(account_id: AccountDep, plan_id: int, review_id: int, body: CloseBody,
          request: Request, s: SessionDep):
    return _act(request, s, account_id, plan_id,
                lambda today: plans.close_review(s, plan_id, review_id, body.outcome, today=today))
