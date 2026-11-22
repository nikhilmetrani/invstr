"""Request-scoped dependencies: the session, the clock and shared app state."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from invstr.calendar import latest_completed_session


def get_session(request: Request) -> Iterator[Session]:
    """One session per request: commit on success, rollback on any error."""
    with request.app.state.session_factory() as s:
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise


def now_of(request: Request) -> datetime:
    return request.app.state.clock()


def today_of(request: Request) -> date:
    return now_of(request).astimezone(ZoneInfo(request.app.state.config.tz)).date()


def fx_fresh_on(request: Request) -> date:
    """The rate date that counts as current: the latest completed session (else today)."""
    return latest_completed_session(now_of(request)) or today_of(request)


SessionDep = Annotated[Session, Depends(get_session)]
