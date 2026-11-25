"""App status (gateway, latest run, notifications), shared by the HTTP route and the MCP tools."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.api.schemas import jsonable, run_view
from invstr.engine.daily_run import RUN_LOCK
from invstr.models import Account, CashEntry, Run

PROBLEM_RUN_DAYS = 10


def latest_runs(s: Session) -> dict:
    """Latest attempt (highest id) per market date."""
    out = {}
    for r in s.scalars(select(Run).order_by(Run.id)):
        out[r.market_date] = r
    return out


def recording_since(s: Session, runs: dict) -> date | None:
    """When the app started recording: the first run's market date, else the earliest cash
    entry of a real (non-REPLAY) account. Hidden replay accounts hold backdated deposits."""
    if runs:
        return min(runs)
    return s.scalar(select(func.min(CashEntry.date)).join(
        Account, Account.id == CashEntry.account_id).where(Account.kind != "REPLAY"))


def status_view(state, s: Session) -> dict:
    """Gateway, latest run and notifications. `state` is the app state. Never pings."""
    from invstr.services.notifications import notification_lists  # it imports this module

    monitor = state.monitor
    runs = latest_runs(s)
    last_run = runs[max(runs)] if runs else None
    return jsonable({
        "ibkr_enabled": state.ibkr_enabled,
        "gateway": monitor.status if monitor is not None else None,
        "last_run": None if last_run is None else run_view(last_run),
        "running": RUN_LOCK.locked(),
        **notification_lists(s, state.clock()),
    })
