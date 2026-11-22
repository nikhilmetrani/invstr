from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from invstr.api.deps import SessionDep, fx_fresh_on, today_of
from invstr.api.schemas import (
    ConvertBody,
    DepositBody,
    jsonable,
    open_position_views,
    trade_view,
)
from invstr.app_settings import get_app_settings
from invstr.models import AccountSnapshot, CashEntry, Position, Symbol, Trade
from invstr.paper.cash import InsufficientCash, balances, convert, deposit, fx_charges_total
from invstr.paper.valuation import account_value, fx_on_or_before

router = APIRouter(prefix="/api/account")


@router.get("")
def account(request: Request, s: SessionDep):
    today = today_of(request)
    val = account_value(s, today, fx_fresh_on=fx_fresh_on(request))
    grouped: dict[str, list] = {"CAD": [], "USD": []}
    for p in open_position_views(s, today):
        grouped[p["currency"]].append(p)
    return jsonable({
        "cad_cash": val.cad_cash, "usd_cash": val.usd_cash,
        "holdings_cad": val.holdings_cad, "total_cad": val.total_cad,
        "usd_cad": val.usd_cad if val.usd_cad > 0 else None, "stale_fx": val.stale_fx,
        "fx_charges_total": fx_charges_total(s), "positions": grouped,
    })


@router.get("/ledger")
def ledger(s: SessionDep, limit: int = Query(200, ge=1, le=1000)):
    cash_rows = s.scalars(
        select(CashEntry).order_by(CashEntry.date.desc(), CashEntry.id.desc()).limit(limit))
    out = [{
        "type": "cash", "id": e.id, "date": e.date, "currency": e.currency,
        "amount": e.amount, "kind": e.kind, "trade_id": e.trade_id, "note": e.note,
    } for e in cash_rows]
    trade_rows = s.execute(
        select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .order_by(Trade.fill_date.desc(), Trade.id.desc()).limit(limit)).all()
    out += [{"type": "trade", "date": t.fill_date, **trade_view(t, sym)}
            for t, sym in trade_rows]
    out.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return jsonable(out[:limit])


@router.get("/history")
def history(s: SessionDep):
    rows = s.scalars(select(AccountSnapshot).order_by(AccountSnapshot.date))
    return jsonable([{"date": r.date, "total_cad": r.total_cad,
                      "net_deposits_cad": r.net_deposits_cad} for r in rows])


@router.post("/deposit")
def make_deposit(body: DepositBody, request: Request, s: SessionDep):
    today = today_of(request)
    deposit(s, body.amount_cad, today, note="Deposit")
    s.commit()
    return jsonable(balances(s))


@router.post("/convert")
def make_convert(body: ConvertBody, request: Request, s: SessionDep):
    today = today_of(request)
    fx = fx_on_or_before(s, today)
    if fx is None:
        raise HTTPException(400, "no USD/CAD rate available yet; wait for a data run")
    try:
        convert(
            s, from_ccy=body.from_ccy, to_ccy=body.to_ccy, amount=body.amount,
            amount_is=body.amount_is, rate=fx.rate,
            charge_pct=get_app_settings(s).fx_charge_pct, on=today, note="Manual conversion",
        )
    except InsufficientCash as e:
        raise HTTPException(400, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    s.commit()
    return jsonable(balances(s))
