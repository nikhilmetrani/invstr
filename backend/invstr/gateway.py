"""IB Gateway connection monitor: connected state and the weekly re-login countdown."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from invstr.calendar import TORONTO

log = logging.getLogger(__name__)

RELOGIN_TIME = time(1, 0)
WARNING_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class GatewayStatus:
    connected: bool
    checked_at: datetime
    last_connected_at: datetime | None
    relogin_due_at: datetime
    relogin_warning: bool


def next_relogin(now: datetime, weekday: int) -> datetime:
    """The next `weekday` (Python numbering, 6 = Sunday) at 01:00 Toronto, strictly after now."""
    if not 0 <= weekday <= 6:
        raise ValueError(f"weekday must be 0..6, got {weekday}")
    local = now.astimezone(TORONTO)
    d = local.date() + timedelta(days=(weekday - local.weekday()) % 7)
    due = datetime.combine(d, RELOGIN_TIME, tzinfo=TORONTO)
    if due <= local:
        due = datetime.combine(d + timedelta(days=7), RELOGIN_TIME, tzinfo=TORONTO)
    return due


class GatewayMonitor:
    """Pings the gateway on demand. `relogin_weekday` may be reassigned when settings change."""

    def __init__(self, ping: Callable[[], bool], relogin_weekday: int,
                 clock: Callable[[], datetime]):
        self._ping = ping
        self.relogin_weekday = relogin_weekday
        self._clock = clock
        self._status: GatewayStatus | None = None

    @property
    def status(self) -> GatewayStatus | None:
        return self._status

    def check(self) -> GatewayStatus:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        try:
            connected = bool(self._ping())
        except Exception:
            log.exception("gateway ping failed")
            connected = False
        prev = self._status
        last = now if connected else (prev.last_connected_at if prev else None)
        due = next_relogin(now, self.relogin_weekday)
        # Compare in UTC: same-tzinfo subtraction would use wall-clock time across DST.
        remaining = due.astimezone(UTC) - now.astimezone(UTC)
        self._status = GatewayStatus(
            connected=connected, checked_at=now, last_connected_at=last,
            relogin_due_at=due, relogin_warning=remaining < WARNING_WINDOW,
        )
        return self._status
