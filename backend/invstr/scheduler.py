"""Background jobs: startup catch-up, the weekday 17:00 run with retries, gateway checks.

Nothing here runs at import time; `start_scheduler` builds and starts the scheduler.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from invstr.calendar import latest_completed_session
from invstr.config import Config
from invstr.data.types import BarSource
from invstr.engine.daily_run import catch_up
from invstr.gateway import GatewayMonitor
from invstr.models import Run

log = logging.getLogger(__name__)

STARTUP_DELAY = timedelta(seconds=5)
RETRY_DELAY = timedelta(minutes=30)
RETRY_UNTIL = time(9, 0)  # retries stop at 09:00 the day after the failed session
GATEWAY_CHECK_MINUTES = 5
RETRY_JOB_ID = "catch-up-retry"


def retry_deadline(now: datetime, tz: ZoneInfo) -> datetime:
    """09:00 on the day after the latest completed session (the day being retried)."""
    session = latest_completed_session(now) or now.astimezone(tz).date()
    return datetime.combine(session + timedelta(days=1), RETRY_UNTIL, tzinfo=tz)


def start_scheduler(
    config: Config,
    session_factory: Callable[[], Session],
    sources: list[BarSource],
    monitor: GatewayMonitor,
    *,
    clock: Callable[[], datetime] | None = None,
    catch_up_fn: Callable[..., list[Run]] = catch_up,
) -> BackgroundScheduler:
    """Build and start the scheduler. `clock` (default: real time) is the `now` given to
    catch-up and used for the retry deadline; job firing times always use real time."""
    tz = ZoneInfo(config.tz)

    def wall() -> datetime:
        return datetime.now(tz)

    now_fn = clock or wall
    sched = BackgroundScheduler(
        timezone=tz,
        job_defaults={"max_instances": 1, "coalesce": True, "misfire_grace_time": 3600},
    )

    def run_catch_up() -> None:
        now = now_fn()
        try:
            runs = catch_up_fn(session_factory, now, sources)
            failed = any(r.status == "FAILED" for r in runs)
        except Exception:
            log.exception("catch-up crashed")
            failed = True
        if not failed:
            return
        if now < retry_deadline(now, tz):
            at = wall() + RETRY_DELAY
            log.warning("run failed; retrying at %s", at)
            # Safe from inside the retry job itself: add_job waits on the jobstore lock the
            # dispatcher holds until it has removed the finished one-off job.
            sched.add_job(run_catch_up, "date", run_date=at, id=RETRY_JOB_ID,
                          replace_existing=True)
        else:
            log.warning("run failed; past the retry deadline, waiting for the next run")

    def check_gateway() -> None:
        try:
            monitor.check()
        except Exception:
            log.exception("gateway check crashed")

    sched.add_job(run_catch_up, "date", run_date=wall() + STARTUP_DELAY, id="catch-up-startup")
    sched.add_job(run_catch_up, "cron", day_of_week="mon-fri", hour=17, minute=0, timezone=tz,
                  id="catch-up-daily")
    sched.add_job(check_gateway, "interval", minutes=GATEWAY_CHECK_MINUTES,
                  next_run_time=wall(), id="gateway-check")
    sched.start()
    return sched
