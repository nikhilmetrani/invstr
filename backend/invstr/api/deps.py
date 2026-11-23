"""Request-scoped dependencies: the session, the clock and shared app state."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from invstr.accounts import get_account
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


def today_from_state(state) -> date:
    """Today in the app's time zone, by the app's clock (the MCP tools have no Request)."""
    return state.clock().astimezone(ZoneInfo(state.config.tz)).date()


def today_of(request: Request) -> date:
    return today_from_state(request.app.state)


def fx_fresh_on(request: Request) -> date:
    """The rate date that counts as current: the latest completed session (else today)."""
    return latest_completed_session(now_of(request)) or today_of(request)


SessionDep = Annotated[Session, Depends(get_session)]


def account_id_of(account_id: int, s: SessionDep) -> int:
    """Resolve the `{account_id}` path parameter, or 404."""
    try:
        get_account(s, account_id)
    except LookupError:
        raise HTTPException(404, "account not found") from None
    return account_id


AccountDep = Annotated[int, Depends(account_id_of)]
