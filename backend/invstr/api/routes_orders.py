"""Order ticket: preview, place, cancel; skipping signals; per-holding stops."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.api.deps import AccountDep, SessionDep, now_of, today_of
from invstr.api.schemas import OrderBody, StopBody, jsonable, order_view, position_view
from invstr.data.store import last_close_on_or_before
from invstr.engine.signals import skip_signal, strategy_stop_pct, suggest
from invstr.fees import fee_cad, fx_fee_of
from invstr.models import HoldingPlan, Order, Position, Signal, SignalAction, Strategy, Symbol
from invstr.money import cash, px, qty_str
from invstr.paper.cash import balances, reserved
from invstr.paper.orders import (
    DuplicateOrder,
    OrderRequest,
    cancel_order,
    max_affordable_shares,
    place_order,
)
from invstr.paper.plans import plan_figures
from invstr.paper.valuation import fx_on_or_before
from invstr.sizing import Sizing, stop_for

router = APIRouter(prefix="/api/accounts/{account_id}")

ZERO = Decimal("0.00")


def _request(body: OrderBody) -> OrderRequest:
    try:
        return body.to_request()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _holdings(s: Session, account_id: int, symbol_id: int) -> list[dict]:
    rows = s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN").order_by(Position.id))
    out = []
    for p in rows:
        st = s.get(Strategy, p.strategy_id) if p.strategy_id is not None else None
        out.append({"id": p.id, "source": p.source,
                    "strategy_name": st.name if st else None, "shares": p.shares})
    return out


def _buy_sizing(s: Session, req: OrderRequest, basis: Decimal, account_id: int,
                today, default_stop_pct: Decimal) -> tuple[Sizing | None, Decimal | None, bool]:
    """(sizing, effective stop, stop_ignored) for a buy ticket.

    The typed stop drives the sizing; NONE sizes from default_stop_pct but sets no
    stop. A PRICE stop at or above the price is ignored (as at fill)."""
    typed = None
    if req.stop_mode == "PCT" and req.stop_value is not None:
        typed = stop_for(basis, req.stop_value)
    elif req.stop_mode == "PRICE":
        typed = px(req.stop_value)
    try:
        sizing = suggest(s, account_id=account_id, symbol_id=req.symbol_id, price=basis,
                         stop_price=typed, today=today, stop_pct=default_stop_pct)
    except ValueError:
        return None, None, req.stop_mode == "PRICE"
    return sizing, (None if req.stop_mode == "NONE" else sizing.stop_price), False


@router.post("/orders/preview")
def preview(account_id: AccountDep, body: OrderBody, request: Request, s: SessionDep):
    """What the ticket would cost, and what is wrong with it. Never writes."""
    req = _request(body)
    sym = s.get(Symbol, req.symbol_id)
    if sym is None:
        raise HTTPException(404, "symbol not found")
    today = today_of(request)
    commission = cash(account_settings(s, account_id).commission_per_trade)
    fee = fx_fee_of(s, account_id)
    bar = last_close_on_or_before(s, sym.id, today)
    last = px(bar.close) if bar is not None else None
    basis = px(req.limit_price) if req.limit_price is not None else last
    if basis is None:
        raise HTTPException(422, "prices are being fetched; try again in a moment")
    usd = sym.currency == "USD"
    fxr = fx_on_or_before(s, today)
    rate = fxr.rate if fxr is not None else None
    if usd and rate is None:
        raise HTTPException(422, "no USD/CAD rate available yet")

    held = reserved(s, account_id=account_id)
    power = {c: v - held[c] for c, v in balances(s, as_of=today, account_id=account_id).items()}
    avail = {c: max(v, ZERO) for c, v in power.items()}
    power_cad = power["CAD"] + (cash(power["USD"] * rate) if rate is not None else ZERO)

    est = cash(basis * req.shares)
    warnings: list[str] = []
    suggested = max_shares = stop_price = None
    default_stop = account_settings(s, account_id).stop_pct
    if req.signal_id is not None:
        sig = s.get(Signal, req.signal_id)
        if sig is not None:
            default_stop = strategy_stop_pct(s, sig.strategy_id)
    convert_cad = fee_charge = ZERO

    if req.side == "BUY":
        sizing, stop_price, ignored = _buy_sizing(s, req, basis, account_id, today, default_stop)
        if sizing is not None:
            suggested, max_shares = sizing.shares, min(sizing.by_risk, sizing.by_cap)
            if req.shares > max_shares:
                warnings.append(f"over your risk limit (max {qty_str(max_shares)})")
            if req.shares > sizing.by_cap:
                warnings.append("over your concentration limit")
        plan = s.scalar(select(HoldingPlan).where(
            HoldingPlan.account_id == account_id, HoldingPlan.symbol_id == sym.id))
        if plan is not None and plan.max_value_cad is not None:
            room = plan_figures(s, plan, today).room_cad
            order_cad = est * (rate if usd else Decimal(1))
            if room is not None and order_cad > room:
                warnings.append(f"over your plan cap (room C${room})")
        if ignored:
            warnings.append("stop is at or above the price; it will be ignored")
        need = est + commission
        if not usd:
            total = need
        else:
            from_usd = min(need, avail["USD"])
            shortfall = need - from_usd
            if shortfall > 0:
                convert_cad = cash(shortfall * rate)
                fee_charge = fee_cad(fee, convert_cad)
            total = cash(from_usd * rate) + convert_cad + fee_charge
        if max_affordable_shares(basis, sym.currency, avail, rate or Decimal(1), fee,
                                 commission) < req.shares:
            warnings.append("not enough cash for all shares")
        if req.order_type == "LIMIT" and last is not None and basis > last:
            warnings.append("limit is above the last close")
    else:
        pos = s.get(Position, req.position_id) if req.position_id is not None else None
        if pos is not None and pos.account_id == account_id and pos.status == "OPEN":
            suggested = max_shares = pos.shares
        # A sell brings cash in: total_cad is the negative of the net proceeds.
        total = -cash((est - commission) * (rate if usd else Decimal(1)))
        if req.order_type == "LIMIT" and last is not None and basis < last:
            warnings.append("limit is below the last close")

    return jsonable({
        "price_basis": basis, "suggested_shares": suggested, "max_shares": max_shares,
        "stop_price": stop_price, "default_stop_pct": default_stop, "est_cost": est, "currency": sym.currency,
        "convert_cad": convert_cad, "fx_fee_cad": fee_charge, "total_cad": total,
        "buying_power_after_cad": cash(power_cad - total), "warnings": warnings,
        "holdings": _holdings(s, account_id, sym.id),
    })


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
    """Set or clear (null) a holding's stop. A stop at or above the last close is refused."""
    pos = s.get(Position, position_id)
    if pos is None or pos.account_id != account_id or pos.status != "OPEN":
        raise HTTPException(404, "position not found")
    if body.stop_price is not None:
        stop = px(body.stop_price)
        bar = last_close_on_or_before(s, pos.symbol_id, today_of(request))
        if bar is not None and stop >= px(bar.close):
            raise HTTPException(422, "stop must be below the last close")
        pos.stop_price = stop
    else:
        pos.stop_price = None
    s.commit()
    return jsonable(position_view(s, pos, s.get(Symbol, pos.symbol_id), today_of(request)))
