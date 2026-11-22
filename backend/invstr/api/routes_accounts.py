"""Accounts: list, create, the all-accounts summary and per-account settings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from invstr.accounts import (
    account_strategy_ids,
    create_account,
    get_account,
    set_account_strategies,
    update_account,
)
from invstr.api.deps import AccountDep, SessionDep, today_of
from invstr.api.schemas import AccountBody, AccountSettingsBody, jsonable
from invstr.models import Strategy
from invstr.money import cash
from invstr.paper.valuation import all_accounts_summary

router = APIRouter(prefix="/api/accounts")


def summary_rows(s, today) -> list[dict]:
    """all_accounts_summary with change_pct rounded to 2 places."""
    return [{**r, "change_pct": None if r["change_pct"] is None else cash(r["change_pct"])}
            for r in all_accounts_summary(s, today)]


@router.get("")
def list_accounts(request: Request, s: SessionDep):
    rows = summary_rows(s, today_of(request))[:-1]  # the last row is the total
    return jsonable([{"id": r["account_id"], "name": r["name"], "platform": r["platform"],
                      "total_cad": r["total_cad"], "change_pct": r["change_pct"]}
                     for r in rows])


@router.post("", status_code=201)
def new_account(body: AccountBody, request: Request, s: SessionDep):
    try:
        acc = create_account(s, body.name, body.platform, body.starting_cash_cad,
                             on=today_of(request))
    except ValueError as e:  # the name is already taken (blank names fail validation)
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    row = next(r for r in summary_rows(s, today_of(request)) if r["account_id"] == acc.id)
    return jsonable({"id": acc.id, "name": acc.name, "platform": acc.platform,
                     "total_cad": row["total_cad"], "change_pct": row["change_pct"]})


@router.get("/summary")
def summary(request: Request, s: SessionDep):
    return jsonable(summary_rows(s, today_of(request)))


def _settings_view(s, account_id: int) -> dict:
    a = get_account(s, account_id)
    return jsonable({
        "name": a.name, "platform": a.platform, "risk_pct": a.risk_pct,
        "concentration_pct": a.concentration_pct, "stop_pct": a.stop_pct,
        "commission_per_trade": a.commission_per_trade, "fx_fee_kind": a.fx_fee_kind,
        "fx_fee_value": a.fx_fee_value,
        "strategy_ids": sorted(account_strategy_ids(s, account_id)),
    })


@router.get("/{account_id}/settings")
def read_settings(account_id: AccountDep, s: SessionDep):
    return _settings_view(s, account_id)


@router.put("/{account_id}/settings")
def write_settings(account_id: AccountDep, body: AccountSettingsBody, s: SessionDep):
    changes = body.model_dump(exclude_none=True)
    strategy_ids = changes.pop("strategy_ids", None)
    try:
        if strategy_ids is not None:
            known = set(s.scalars(select(Strategy.id)))
            if not set(strategy_ids) <= known:
                raise ValueError("unknown strategy id")
        update_account(s, account_id, **changes)
        if strategy_ids is not None:
            set_account_strategies(s, account_id, strategy_ids)
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return _settings_view(s, account_id)
