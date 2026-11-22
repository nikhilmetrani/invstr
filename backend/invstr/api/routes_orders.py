from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy.orm import Session

from invstr.api.deps import SessionDep, now_of
from invstr.api.schemas import ActBody, ManualOrderBody, jsonable, order_view
from invstr.models import Order, Signal, Symbol
from invstr.paper.orders import DuplicateOrder, cancel_order, place_order

router = APIRouter(prefix="/api")


def _place(s: Session, now, **kw) -> dict:
    try:
        order = place_order(s, now=now, **kw)
    except DuplicateOrder as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    s.commit()
    return jsonable(order_view(order, s.get(Symbol, order.symbol_id)))


@router.post("/signals/{signal_id}/act")
def act(signal_id: int, request: Request, s: SessionDep, body: ActBody | None = None):
    sig = s.get(Signal, signal_id)
    if sig is None:
        raise HTTPException(404, "signal not found")
    if sig.status != "NEW":
        raise HTTPException(409, f"signal is already {sig.status}")
    body = body or ActBody()
    return _place(
        s, now_of(request), side=sig.side, symbol_id=sig.symbol_id,
        strategy_id=sig.strategy_id, signal_id=sig.id, rank_score=sig.rank_score,
        position_id=sig.position_id if sig.side == "SELL" else None,
        risk_pct=body.risk_pct, concentration_pct=body.concentration_pct,
    )


@router.post("/signals/{signal_id}/skip")
def skip(signal_id: int, s: SessionDep):
    sig = s.get(Signal, signal_id)
    if sig is None:
        raise HTTPException(404, "signal not found")
    if sig.status != "NEW":
        raise HTTPException(409, f"signal is already {sig.status}")
    sig.status = "SKIPPED"
    s.commit()
    return jsonable({"id": sig.id, "status": sig.status, "side": sig.side,
                     "symbol_id": sig.symbol_id, "run_date": sig.run_date})


@router.post("/orders")
def manual_order(body: ManualOrderBody, request: Request, s: SessionDep):
    return _place(
        s, now_of(request), side=body.side, symbol_id=body.symbol_id, strategy_id=None,
        position_id=body.position_id, risk_pct=body.risk_pct,
        concentration_pct=body.concentration_pct,
    )


@router.delete("/orders/{order_id}", status_code=204)
def delete_order(order_id: int, s: SessionDep):
    order = s.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "order not found")
    try:
        cancel_order(s, order_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    s.commit()
    return Response(status_code=204)
