from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from invstr.api.deps import SessionDep
from invstr.api.schemas import jsonable, run_view
from invstr.engine.daily_run import RUN_LOCK, RunInProgress, catch_up
from invstr.models import Run

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/runs")


@router.get("")
def list_runs(s: SessionDep, limit: int = Query(30, ge=1, le=500)):
    rows = s.scalars(select(Run).order_by(Run.id.desc()).limit(limit))
    return jsonable([run_view(r) for r in rows])


@router.post("", status_code=202)
def trigger_run(request: Request):
    """Start a catch-up in a background thread (never run_day directly)."""
    if RUN_LOCK.locked():
        raise HTTPException(409, "a run is already in progress")
    state = request.app.state
    now = state.clock()

    def work() -> None:
        try:
            catch_up(state.session_factory, now, state.sources)
        except RunInProgress:
            log.info("manual run skipped: another run holds the lock")
        except Exception:
            log.exception("manual run crashed")

    thread = threading.Thread(target=work, name="manual-run", daemon=True)
    state.run_thread = thread
    thread.start()
    return {"status": "started"}
