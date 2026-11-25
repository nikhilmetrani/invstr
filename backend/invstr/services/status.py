"""App status (gateway, latest run, run problems), shared by the HTTP route and the MCP tools."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.api.schemas import jsonable, run_view
from invstr.calendar import latest_completed_session, run_days
from invstr.engine.daily_run import RUN_LOCK
from invstr.models import Account, CashEntry, Run

PROBLEM_RUN_DAYS = 10


def latest_runs(s: Session) -> dict:
    """Latest attempt (highest id) per market date."""
    out = {}
    for r in s.scalars(select(Run).order_by(Run.id)):
        out[r.market_date] = r
    return out


def problems_for(runs: dict, latest: date | None, since: date | None) -> list[str]:
    """Problems among the last 10 run days up to `latest` (the latest completed session).

    `since` is when the app started recording (days before it are not "missed")."""
    if latest is None:
        return []
    window = run_days(latest - timedelta(days=21), latest)[-PROBLEM_RUN_DAYS:]
    out = []
    for d in window:
        r = runs.get(d)
        if r is None:
            if since is not None and d >= since:
                out.append(f"missed: {d.isoformat()} not processed yet")
            continue
        if r.status != "OK":
            detail = f": {r.message}" if r.message else ""
            label = {"FAILED": "run failed", "PARTIAL": "run incomplete"}.get(r.status, r.status)
            out.append(f"{d.isoformat()} {label}{detail}")
        if r.late:
            out.append(f"caught up late: {d.isoformat()}")
    return out


def recording_since(s: Session, runs: dict) -> date | None:
    """When the app started recording: the first run's market date, else the earliest cash
    entry of a real (non-REPLAY) account. Hidden replay accounts hold backdated deposits."""
    if runs:
        return min(runs)
    return s.scalar(select(func.min(CashEntry.date)).join(
        Account, Account.id == CashEntry.account_id).where(Account.kind != "REPLAY"))


def status_view(state, s: Session) -> dict:
    """Gateway, latest run and run problems. `state` is the app state. Never pings."""
    monitor = state.monitor
    runs = latest_runs(s)
    last_run = runs[max(runs)] if runs else None
    return jsonable({
        "ibkr_enabled": state.ibkr_enabled,
        "gateway": monitor.status if monitor is not None else None,
        "last_run": None if last_run is None else run_view(last_run),
        "running": RUN_LOCK.locked(),
        "problems": problems_for(runs, latest_completed_session(state.clock()),
                                 recording_since(s, runs)),
    })
