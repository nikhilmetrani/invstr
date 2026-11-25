"""Morning scan visibility: per-account state and picks, history, and a retry."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, date

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from invstr.accounts import get_account
from invstr.api.deps import SessionDep, now_of, today_of
from invstr.api.schemas import jsonable
from invstr.calendar import session_close_ts, session_open_ts
from invstr.day.live import DAY_LOCK, load_progress, save_progress
from invstr.day.scan import MARKET_CURRENCY, needed_markets, run_scan
from invstr.models import DayScan
from invstr.services.scan_view import account_scan, scan_history

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

BUSY_MESSAGE = "The app is catching up and will scan as soon as it's free."


def _live_account(s, account_id: int) -> None:
    try:
        acc = get_account(s, account_id)
    except LookupError:
        raise HTTPException(404, "account not found") from None
    if acc.kind == "REPLAY":
        raise HTTPException(404, "account not found")


@router.get("/accounts/{account_id}/scan")
def read_scan(account_id: int, request: Request, s: SessionDep, date: date | None = None):
    _live_account(s, account_id)
    th = getattr(request.app.state, "scan_thread", None)
    return jsonable(account_scan(s, account_id, date or today_of(request), now_of(request),
                                 retrying=th is not None and th.is_alive()))


@router.get("/accounts/{account_id}/scans")
def read_history(account_id: int, request: Request, s: SessionDep):
    _live_account(s, account_id)
    return jsonable(scan_history(s, account_id, today_of(request), now=now_of(request)))


@router.post("/scans/retry", status_code=202)
def retry_scan(request: Request, s: SessionDep):
    """Scan the needed markets that have no picks today and are open right now, in a
    background thread under DAY_LOCK."""
    now = now_of(request)
    today = today_of(request)
    at = now.astimezone(UTC).replace(tzinfo=None)
    have = set(s.scalars(select(DayScan.market).where(DayScan.date == today).distinct()))
    missing = []
    for m in needed_markets(s, today):
        opens = session_open_ts(MARKET_CURRENCY[m], today)
        closes = session_close_ts(MARKET_CURRENCY[m], today)
        if m not in have and opens and closes and opens <= at < closes:
            missing.append(m)
    if not missing:
        raise HTTPException(422, "no market that needs a scan is open right now")
    if not DAY_LOCK.acquire():
        # The loop scans missing markets by itself once it's free; nothing to start.
        return {"busy": True, "message": BUSY_MESSAGE}
    state = request.app.state

    def work() -> None:
        try:
            with state.session_factory() as ses:
                try:
                    # The lock is ours now: a live tick may have scanned some meanwhile.
                    have_now = set(ses.scalars(select(DayScan.market).where(
                        DayScan.date == today).distinct()))
                    todo = [m for m in missing if m not in have_now]
                    if todo:
                        run_scan(ses, state.intraday_sources, day=today, at=at, markets=todo)
                        p = load_progress(ses, today)
                        p.scanned += [m for m in todo if m not in p.scanned]
                        save_progress(ses, today, p)
                    ses.commit()
                except Exception:
                    ses.rollback()
                    logger.exception("scan retry failed")
        finally:
            DAY_LOCK.release()

    try:
        t = threading.Thread(target=work, name="scan-retry", daemon=True)
        t.start()
    except Exception:
        DAY_LOCK.release()
        raise
    state.scan_thread = t
    return {"started": missing}
