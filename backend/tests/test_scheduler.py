from datetime import datetime, timedelta

import pytest

from invstr.calendar import TORONTO
from invstr.engine.daily_run import RunInProgress
from invstr.models import Run
from invstr.scheduler import (
    FOLLOW_UP_DELAY,
    RETRY_DELAY,
    RETRY_JOB_ID,
    CatchUpJob,
    may_retry,
    retry_deadline,
)

FRI_17 = datetime(2026, 11, 20, 17, 0, tzinfo=TORONTO)
WALL = datetime(2026, 11, 21, 12, 0, tzinfo=TORONTO)  # real time differs from the clock


class FakeScheduler:
    def __init__(self):
        self.added = []

    def add_job(self, func, trigger, **kw):
        self.added.append((func, trigger, kw))


def _job(result, now=FRI_17):
    sched = FakeScheduler()

    def fake_catch_up(sf, n, sources):
        if isinstance(result, Exception):
            raise result
        return result

    job = CatchUpJob(sched, None, [], tz=TORONTO, clock=lambda: now, wall=lambda: WALL,
                     catch_up_fn=fake_catch_up)
    return job, sched


def test_retry_deadline_friday_evening():
    assert retry_deadline(FRI_17, TORONTO) == datetime(2026, 11, 21, 9, 0, tzinfo=TORONTO)
    assert may_retry(FRI_17, RETRY_DELAY, TORONTO)
    assert may_retry(datetime(2026, 11, 21, 8, 30, tzinfo=TORONTO), RETRY_DELAY, TORONTO)
    assert not may_retry(datetime(2026, 11, 21, 8, 31, tzinfo=TORONTO), RETRY_DELAY, TORONTO)


def test_no_retry_for_sunday_startup_failure():
    sun = datetime(2026, 11, 22, 12, 0, tzinfo=TORONTO)
    assert retry_deadline(sun, TORONTO) == datetime(2026, 11, 21, 9, 0, tzinfo=TORONTO)
    assert not may_retry(sun, RETRY_DELAY, TORONTO)


def test_holiday_deadline_follows_previous_session():
    # Fri 2026-12-25: NYSE and TSX closed. Latest session is Thu 12-24 -> deadline 12-25 09:00.
    xmas_morning = datetime(2026, 12, 25, 8, 0, tzinfo=TORONTO)
    assert retry_deadline(xmas_morning, TORONTO) == datetime(2026, 12, 25, 9, 0, tzinfo=TORONTO)
    assert may_retry(xmas_morning, RETRY_DELAY, TORONTO)
    xmas_evening = datetime(2026, 12, 25, 17, 30, tzinfo=TORONTO)
    assert not may_retry(xmas_evening, RETRY_DELAY, TORONTO)


def test_failed_run_schedules_retry():
    job, sched = _job([Run(status="OK"), Run(status="FAILED")])
    job()
    [(func, trigger, kw)] = sched.added
    assert func is job and trigger == "date"
    assert kw["run_date"] == WALL + RETRY_DELAY  # fire times use real time
    assert kw["id"] == RETRY_JOB_ID and kw["replace_existing"] is True


def test_crash_schedules_retry():
    job, sched = _job(RuntimeError("db gone"))
    job()
    assert sched.added[0][2]["run_date"] == WALL + RETRY_DELAY


def test_lock_skip_schedules_short_follow_up():
    job, sched = _job(RunInProgress("busy"))
    job()
    [(func, _trigger, kw)] = sched.added
    assert func is job and kw["run_date"] == WALL + FOLLOW_UP_DELAY


@pytest.mark.parametrize("result", [[], [Run(status="OK"), Run(status="PARTIAL")]])
def test_success_schedules_nothing(result):
    job, sched = _job(result)
    job()
    assert sched.added == []


@pytest.mark.parametrize("result", [[Run(status="FAILED")], RunInProgress("busy")])
def test_nothing_scheduled_past_deadline(result):
    job, sched = _job(result, now=datetime(2026, 11, 21, 9, 0, tzinfo=TORONTO) - timedelta(
        minutes=1))
    job()
    assert sched.added == []


# --- F5: PARTIAL runs that may still improve get a same-evening retry --------------------


def test_partial_with_missing_symbols_schedules_retry():
    job, sched = _job([Run(status="PARTIAL", missing_symbols=["AAA"],
                           message="missing bars: AAA")])
    job()
    assert sched.added[0][2]["run_date"] == WALL + RETRY_DELAY


def test_partial_with_stale_fx_only_schedules_retry():
    job, sched = _job([Run(status="PARTIAL", missing_symbols=[],
                           message="stale FX rate from 2026-11-19")])
    job()
    assert sched.added[0][2]["run_date"] == WALL + RETRY_DELAY


def test_partial_without_fetchable_problem_does_not_retry():
    job, sched = _job([Run(status="PARTIAL", missing_symbols=[],
                           message="price history changed for AAA — check position")])
    job()
    assert sched.added == []


def test_partial_retry_respects_deadline():
    late = datetime(2026, 11, 21, 8, 45, tzinfo=TORONTO)
    job, sched = _job([Run(status="PARTIAL", missing_symbols=["AAA"])], now=late)
    job()
    assert sched.added == []


def test_day_live_job_every_minute_on_weekdays(monkeypatch):
    import invstr.scheduler as scheduler_mod
    from invstr.config import Config

    class Recorder(FakeScheduler):
        def __init__(self, **kw):
            super().__init__()

        def start(self):
            pass

    monkeypatch.setattr(scheduler_mod, "BackgroundScheduler", Recorder)

    def tick():
        pass

    monkeypatch.setenv("TZ", "UTC")  # the app's zone doesn't move market hours
    assert Config().tz == "UTC"
    sched = scheduler_mod.start_scheduler(Config(), None, [], None, day_live=tick)
    [(func, trigger, kw)] = [j for j in sched.added if j[2]["id"] == "day-live"]
    assert func is tick and trigger == "cron"
    assert (kw["day_of_week"], kw["hour"], kw["minute"]) == ("mon-fri", "9-16", "*")
    assert kw["timezone"] == TORONTO
    without = scheduler_mod.start_scheduler(Config(), None, [], None)
    assert all(j[2]["id"] != "day-live" for j in without.added)
