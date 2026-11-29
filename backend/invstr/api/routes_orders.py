"""Order ticket: preview, place, cancel; skipping signals; per-holding stops."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request, Response

from invstr.api.deps import AccountDep, SessionDep, now_of, today_of
from invstr.api.schemas import OrderBody, StopBody, jsonable, order_view, position_view
from invstr.data.store import last_close_on_or_before
from invstr.direction import SHORT
from invstr.engine.signals import skip_signal
from invstr.models import Order, Position, Signal, SignalAction, Symbol
from invstr.money import px
from invstr.paper.orders import (
    DuplicateOrder,
    OrderRequest,
    cancel_order,
    place_order,
)
from invstr.services.orders import preview_order

router = APIRouter(prefix="/api/accounts/{account_id}")

ZERO = Decimal("0.00")


def _request(body: OrderBody) -> OrderRequest:
    try:
        return body.to_request()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/orders/preview")
def preview(account_id: AccountDep, body: OrderBody, request: Request, s: SessionDep):
    """What the ticket would cost, and what is wrong with it. Never writes."""
    req = _request(body)
    try:
        return preview_order(s, account_id, req, today=today_of(request),
                             now=now_of(request))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/orders", status_code=201)
def place(account_id: AccountDep, body: OrderBody, request: Request, s: SessionDep):
    req = _request(body)
    try:
        order = place_order(s, req, account_id=account_id, now=now_of(request))
    except DuplicateOrder as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return jsonable(order_view(order, s.get(Symbol, order.symbol_id)))


@router.delete("/orders/{order_id}", status_code=204)
def delete_order(account_id: AccountDep, order_id: int, s: SessionDep):
    order = s.get(Order, order_id)
    if order is None or order.account_id != account_id:
        raise HTTPException(404, "order not found")
    try:
        cancel_order(s, order_id, account_id=account_id)
    except ValueError as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return Response(status_code=204)


@router.post("/signals/{signal_id}/skip")
def skip(account_id: AccountDep, signal_id: int, s: SessionDep):
    sig = s.get(Signal, signal_id)
    if sig is None:
        raise HTTPException(404, "signal not found")
    action = s.get(SignalAction, (signal_id, account_id))
    if sig.status != "NEW" or action is not None:
        raise HTTPException(409, f"signal is already {action.status if action else sig.status}")
    skip_signal(s, signal_id, account_id=account_id)
    s.commit()
    return jsonable({"id": sig.id, "status": "SKIPPED", "side": sig.side,
                     "symbol_id": sig.symbol_id, "run_date": sig.run_date})


@router.put("/positions/{position_id}/stop")
def set_stop(account_id: AccountDep, position_id: int, body: StopBody, request: Request,
             s: SessionDep):
    """Set or clear (null) a holding's stop. A stop at or above the last close is refused
    (at or below it for a short)."""
    pos = s.get(Position, position_id)
    if pos is None or pos.account_id != account_id or pos.status != "OPEN":
        raise HTTPException(404, "position not found")
    if body.stop_price is not None:
        stop = px(body.stop_price)
        bar = last_close_on_or_before(s, pos.symbol_id, today_of(request))
        if bar is not None:
            close = px(bar.close)
            if pos.direction == SHORT and stop <= close:
                raise HTTPException(422, "a short's stop must be above the last close")
            if pos.direction != SHORT and stop >= close:
                raise HTTPException(422, "stop must be below the last close")
        pos.stop_price = stop
    else:
        pos.stop_price = None
    s.commit()
    return jsonable(position_view(s, pos, s.get(Symbol, pos.symbol_id), today_of(request)))
