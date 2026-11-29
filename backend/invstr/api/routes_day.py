"""Day trading: the live page, bracket orders and scans."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, Request, Response

from invstr.api.deps import SessionDep, now_of, today_of
from invstr.api.schemas import BracketBody, jsonable
from invstr.day.live import live_state
from invstr.day.orders import cancel_day_order, place_bracket, sell_now
from invstr.models import Symbol
from invstr.services.day import (
    order_view,
    preview_bracket,
    require_day,
    scan_rows,
)
from invstr.services.day_chart import day_value_series

router = APIRouter(prefix="/api/day")
logger = logging.getLogger(__name__)


def _utc_naive(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None)


def _day(s, account_id: int) -> int:
    """The day account's id: 404 when unknown, 422 for another kind of account."""
    try:
        require_day(s, account_id)
    except LookupError:
        raise HTTPException(404, "account not found") from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return account_id


@router.get("/accounts/{account_id}/live")
def live(account_id: int, request: Request, s: SessionDep):
    _day(s, account_id)
    return jsonable(live_state(s, account_id, now=now_of(request)))


@router.get("/accounts/{account_id}/chart")
def chart(account_id: int, request: Request, s: SessionDep, day: date | None = None):
    """The account's value minute by minute through a session (today once a market has
    opened, else the latest session), with its fills as marks."""
    _day(s, account_id)
    return jsonable(day_value_series(s, account_id, now_of(request), day))


@router.post("/accounts/{account_id}/orders/preview")
def preview(account_id: int, body: BracketBody, request: Request, s: SessionDep):
    """What the bracket would cost and risk, or why it is refused. Never writes."""
    _day(s, account_id)
    try:
        return jsonable(preview_bracket(s, account_id, body.to_request(),
                                        at=_utc_naive(now_of(request))))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/accounts/{account_id}/orders", status_code=201)
def place(account_id: int, body: BracketBody, request: Request, s: SessionDep):
    _day(s, account_id)
    try:
        order = place_bracket(s, account_id, body.to_request(), at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # a limit the account sets, or an invalid ticket
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return order_view(order, s.get(Symbol, order.symbol_id))


@router.delete("/accounts/{account_id}/orders/{order_id}", status_code=204)
def cancel(account_id: int, order_id: int, request: Request, s: SessionDep):
    _day(s, account_id)
    try:
        cancel_day_order(s, account_id, order_id, at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # no longer pending
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return Response(status_code=204)


@router.post("/accounts/{account_id}/positions/{position_id}/sell", status_code=201)
def sell(account_id: int, position_id: int, request: Request, s: SessionDep):
    """Sell (a long) or cover (a short) the whole position on the next bar."""
    _day(s, account_id)
    try:
        order = sell_now(s, account_id, position_id, at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # closed, or a sell or cover is already waiting
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return order_view(order, s.get(Symbol, order.symbol_id))


@router.get("/scans")
def scans(request: Request, s: SessionDep, date: date | None = None):
    return scan_rows(s, date or today_of(request))
