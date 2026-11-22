from datetime import UTC, datetime, timedelta

import pytest

from invstr.calendar import TORONTO
from invstr.gateway import GatewayMonitor, GatewayStatus


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def test_gateway_relogin_warning():
    clock = Clock(datetime(2026, 11, 21, 2, 0, tzinfo=TORONTO))  # Saturday
    mon = GatewayMonitor(lambda: True, relogin_weekday=6, clock=clock)
    st = mon.check()
    assert st.relogin_due_at == datetime(2026, 11, 22, 1, 0, tzinfo=TORONTO)
    assert st.relogin_warning is True

    clock.now = datetime(2026, 11, 19, 12, 0, tzinfo=TORONTO)  # Thursday
    st = mon.check()
    assert st.relogin_due_at == datetime(2026, 11, 22, 1, 0, tzinfo=TORONTO)
    assert st.relogin_warning is False


def test_relogin_due_strictly_after_now():
    at_due = datetime(2026, 11, 22, 1, 0, tzinfo=TORONTO)
    mon = GatewayMonitor(lambda: True, relogin_weekday=6, clock=Clock(at_due))
    assert mon.check().relogin_due_at == datetime(2026, 11, 29, 1, 0, tzinfo=TORONTO)


def test_relogin_warning_uses_real_elapsed_time_across_dst():
    # DST ends Sun 2026-11-01 02:00 EDT -> 01:00 EST. From Sun 01:30 EDT to Mon 01:00 EST is
    # 23.5 h of wall clock but 24.5 h of real time, so no warning yet.
    sun = datetime(2026, 11, 1, 1, 30, tzinfo=TORONTO)  # fold=0: the EDT 01:30
    st = GatewayMonitor(lambda: True, relogin_weekday=0, clock=Clock(sun)).check()
    assert st.relogin_due_at == datetime(2026, 11, 2, 1, 0, tzinfo=TORONTO)
    assert st.relogin_due_at.astimezone(UTC) - sun.astimezone(UTC) == timedelta(hours=24.5)
    assert st.relogin_warning is False


def test_connected_tracking_and_status():
    up = {"v": True}
    clock = Clock(datetime(2026, 11, 19, 12, 0, tzinfo=TORONTO))
    mon = GatewayMonitor(lambda: up["v"], 6, clock)
    assert mon.status is None
    first = mon.check()
    assert isinstance(first, GatewayStatus)
    assert first.connected and first.last_connected_at == clock.now
    assert first.checked_at == clock.now and mon.status == first

    t0 = clock.now
    clock.now = t0 + timedelta(minutes=5)
    up["v"] = False
    second = mon.check()
    assert not second.connected
    assert second.last_connected_at == t0 and second.checked_at == clock.now


def test_ping_exception_means_disconnected():
    def ping():
        raise OSError("refused")

    st = GatewayMonitor(ping, 6, Clock(datetime(2026, 11, 19, tzinfo=TORONTO))).check()
    assert st.connected is False and st.last_connected_at is None


def test_naive_clock_rejected():
    with pytest.raises(ValueError):
        GatewayMonitor(lambda: True, 6, lambda: datetime(2026, 11, 19)).check()
