"""Background jobs: startup catch-up, the weekday 17:00 run with retries, gateway checks.

Nothing here runs at import time; `start_scheduler` builds and starts the scheduler.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from invstr.calendar import TORONTO, latest_completed_session
from invstr.config import Config
from invstr.data.types import BarSource
from invstr.engine.daily_run import RunInProgress, catch_up, worth_retrying
from invstr.gateway import GatewayMonitor
from invstr.models import Run

log = logging.getLogger(__name__)

STARTUP_DELAY = timedelta(seconds=5)
RETRY_DELAY = timedelta(minutes=30)  # after a FAILED run, or a PARTIAL one worth retrying
FOLLOW_UP_DELAY = timedelta(minutes=2)  # after a run skipped because another held the lock
RETRY_UNTIL = time(9, 0)  # retries stop at 09:00 the day after the failed session
GATEWAY_CHECK_MINUTES = 5
RETRY_JOB_ID = "catch-up-retry"


def retry_deadline(now: datetime, tz: ZoneInfo) -> datetime:
    """09:00 on the day after the latest completed session (the day being retried)."""
    session = latest_completed_session(now) or now.astimezone(tz).date()
    return datetime.combine(session + timedelta(days=1), RETRY_UNTIL, tzinfo=tz)


def may_retry(now: datetime, delay: timedelta, tz: ZoneInfo) -> bool:
    """A retry `delay` from now still falls on or before the deadline."""
    return now + delay <= retry_deadline(now, tz)


class CatchUpJob:
    """The catch-up job body. Schedules its own one-off follow-up on `scheduler`:
    RETRY_DELAY after a FAILED run, a PARTIAL one with missing bars or stale FX, or a
    crash; FOLLOW_UP_DELAY after a lock skip; in every case only while the follow-up is
    before the retry deadline."""

    def __init__(
        self,
        scheduler: Any,  # anything with APScheduler's add_job
        session_factory: Callable[[], Session],
        sources: list[BarSource],
        *,
        tz: ZoneInfo,
        clock: Callable[[], datetime],
        wall: Callable[[], datetime],
        catch_up_fn: Callable[..., list[Run]] = catch_up,
    ):
        self.scheduler = scheduler
        self.session_factory = session_factory
        self.sources = sources
        self.tz = tz
        self.clock = clock
        self.wall = wall
        self.catch_up_fn = catch_up_fn

    def __call__(self) -> None:
        now = self.clock()
        try:
            runs = self.catch_up_fn(self.session_factory, now, self.sources)
            delay = RETRY_DELAY if any(worth_retrying(r) for r in runs) else None
        except RunInProgress:
            delay = FOLLOW_UP_DELAY
        except Exception:
            log.exception("catch-up crashed")
            delay = RETRY_DELAY
        if delay is None:
            return
        if not may_retry(now, delay, self.tz):
            log.warning("catch-up incomplete; past the retry deadline, waiting for next run")
            return
        at = self.wall() + delay
        log.warning("catch-up incomplete; running again at %s", at)
        # Safe from inside the retry job itself: add_job waits on the jobstore lock the
        # dispatcher holds until it has removed the finished one-off job.
        self.scheduler.add_job(self, "date", run_date=at, id=RETRY_JOB_ID,
                               replace_existing=True)


def start_scheduler(
    config: Config,
    session_factory: Callable[[], Session],
    sources: list[BarSource],
    monitor: GatewayMonitor | None,
    *,
    clock: Callable[[], datetime] | None = None,
    catch_up_fn: Callable[..., list[Run]] = catch_up,
    day_live: Callable[[], None] | None = None,
) -> BackgroundScheduler:
    """Build and start the scheduler. `clock` (default: real time) is the `now` given to
    catch-up and used for the retry deadline; job firing times always use real time.
    `day_live` (the live loop's tick) runs every minute 09:00-16:59 on weekdays; the tick
    itself keeps to 09:30-16:30, market days and existing DAY accounts."""
    tz = ZoneInfo(config.tz)

    def wall() -> datetime:
        return datetime.now(tz)

    sched = BackgroundScheduler(
        timezone=tz,
        job_defaults={"max_instances": 1, "coalesce": True, "misfire_grace_time": 3600},
    )
    job = CatchUpJob(sched, session_factory, sources, tz=tz, clock=clock or wall, wall=wall,
                     catch_up_fn=catch_up_fn)

    def check_gateway() -> None:
        try:
            monitor.check()
        except Exception:
            log.exception("gateway check crashed")

    sched.add_job(job, "date", run_date=wall() + STARTUP_DELAY, id="catch-up-startup")
    sched.add_job(job, "cron", day_of_week="mon-fri", hour=17, minute=0, timezone=tz,
                  id="catch-up-daily")
    if day_live is not None:
        sched.add_job(day_live, "cron", day_of_week="mon-fri", hour="9-16", minute="*",
                      timezone=TORONTO, id="day-live")  # market hours, whatever TZ is
    if monitor is not None:
        sched.add_job(check_gateway, "interval", minutes=GATEWAY_CHECK_MINUTES,
                      next_run_time=wall(), id="gateway-check")
    sched.start()
    return sched
