"""Per-account ledger, history and cash movements."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import select

from invstr.api.deps import AccountDep, SessionDep, fx_fresh_on, today_of
from invstr.api.schemas import ConvertBody, DepositBody, jsonable, trade_view
from invstr.fees import fx_fee_of
from invstr.models import Account, AccountFlow, AccountSnapshot, CashEntry, Position, Symbol, Trade
from invstr.money import cash
from invstr.paper.cash import InsufficientCash, balances, convert, deposit
from invstr.paper.valuation import RANGE_DAYS, account_value, fx_on_or_before, start_point
from invstr.replays.common import account_positions
from invstr.services import activity

router = APIRouter(prefix="/api/accounts/{account_id}")


@router.get("/ledger")
def ledger(account_id: AccountDep, s: SessionDep, limit: int = Query(200, ge=1, le=1000)):
    """Cash entries (a position's, such as a borrow fee, with its ticker), trades and import
    flows (IMPORT / REIMPORT markers), newest first."""
    cash_rows = s.scalars(
        select(CashEntry).where(CashEntry.account_id == account_id)
        .order_by(CashEntry.date.desc(), CashEntry.id.desc()).limit(limit)).all()
    # entries tied to a position (BORROW_FEE) name its stock
    pos_ids = {e.position_id for e in cash_rows if e.position_id}
    held = dict(s.execute(select(Position.id, Symbol.ticker).join(
        Symbol, Symbol.id == Position.symbol_id).where(Position.id.in_(pos_ids))).all()) if pos_ids else {}
    out = [{
        "type": "cash", "id": e.id, "date": e.date, "currency": e.currency,
        "amount": e.amount, "kind": e.kind, "trade_id": e.trade_id, "note": e.note,
        "position_id": e.position_id, "ticker": held.get(e.position_id),
    } for e in cash_rows]
    trade_rows = s.execute(
        select(Trade, Symbol, Position).join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == account_id)
        .order_by(Trade.fill_date.desc(), Trade.id.desc()).limit(limit)).all()
    names = activity.strategy_names(s, {p.strategy_id for _, _, p in trade_rows if p.strategy_id})
    out += [{"type": "trade", "date": t.fill_date, **trade_view(t, sym, pos),
             "symbol_id": sym.id, "strategy_id": pos.strategy_id,
             "strategy_name": names.get(pos.strategy_id) if pos.strategy_id else None,
             "value": cash(t.shares * t.price), "pnl_pct": activity.pnl_pct(t)}
            for t, sym, pos in trade_rows]
    flow_rows = s.scalars(
        select(AccountFlow).where(AccountFlow.account_id == account_id)
        .order_by(AccountFlow.date.desc(), AccountFlow.id.desc()).limit(limit))
    out += [{"type": "flow", "id": f.id, "date": f.date, "kind": f.kind,
             "amount_cad": f.amount_cad, "note": f.note} for f in flow_rows]
    out.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return jsonable(out[:limit])


@router.get("/ledger.csv")
def ledger_csv(account_id: AccountDep, s: SessionDep):
    return Response(activity.ledger_csv(s, account_id), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="activity-{account_id}.csv"'})


@router.get("/activity/summary")
def activity_summary(account_id: AccountDep, request: Request, s: SessionDep,
                     since: date | None = None):
    """Totals for the Activity page over `since`..today (all time without `since`)."""
    return jsonable(activity.summary(s, account_id, today_of(request), since))


@router.get("/history")
def history(account_id: AccountDep, request: Request, s: SessionDep,
            range_: Literal["1W", "1M", "3M", "1Y", "ALL"] = Query("ALL", alias="range")):
    """Daily snapshots in the range, plus the account's starting point (its first deposits, the
    day before them) when that is before the first snapshot, and a live point for today when
    today has no snapshot yet, so a new account (a day account before its first snapshot) has
    a line and every chart ends at today's value."""
    today = today_of(request)
    since = None if range_ == "ALL" else today - timedelta(days=RANGE_DAYS[range_])
    q = select(AccountSnapshot).where(AccountSnapshot.account_id == account_id)
    pts = {r.date: r.total_cad for r in s.scalars(q.order_by(AccountSnapshot.date))}
    base = start_point(s, account_id)
    if base is not None and base[0] < today and (not pts or base[0] < min(pts)):
        pts[base[0]] = base[1][0]
    if pts and today not in pts:
        pts[today] = account_value(s, today, account_id=account_id,
                                   fx_fresh_on=fx_fresh_on(request)).total_cad
    return jsonable([{"date": d, "total_cad": v} for d, v in sorted(pts.items())
                     if since is None or d >= since])


@router.get("/positions")
def positions(account_id: AccountDep, request: Request, s: SessionDep,
              range_: Literal["TODAY", "1W", "1M", "3M", "1Y", "ALL"] = Query("ALL", alias="range")):
    """The account's positions held at some point in the range (sold ones included), shaped
    like a replay's (`replays.common.account_positions`), for the Trades section; `start` and
    `end` bound its timeline."""
    today = today_of(request)
    since = (None if range_ == "ALL" else today if range_ == "TODAY"
             else today - timedelta(days=RANGE_DAYS[range_]))
    acc = s.get(Account, account_id)
    rows = account_positions(s, account_id, day=acc.kind == "DAY", last_day=today, since=since)
    start = since or min((date.fromisoformat(r["bought_date"]) for r in rows), default=today)
    return jsonable({"kind": acc.kind, "start": start, "end": today, "positions": rows})


@router.post("/deposit")
def make_deposit(account_id: AccountDep, body: DepositBody, request: Request, s: SessionDep):
    deposit(s, body.amount_cad, today_of(request), note="Deposit", account_id=account_id)
    s.commit()
    return jsonable(balances(s, account_id=account_id))


@router.post("/convert")
def make_convert(account_id: AccountDep, body: ConvertBody, request: Request, s: SessionDep):
    today = today_of(request)
    fx = fx_on_or_before(s, today)
    if fx is None:
        raise HTTPException(400, "no USD/CAD rate available yet; wait for a data run")
    try:
        convert(
            s, account_id=account_id, from_ccy=body.from_ccy, to_ccy=body.to_ccy,
            amount=body.amount, amount_is=body.amount_is, rate=fx.rate,
            fee=fx_fee_of(s, account_id), on=today, note="Manual conversion",
        )
    except InsufficientCash as e:
        s.rollback()
        raise HTTPException(400, str(e)) from e
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return jsonable(balances(s, account_id=account_id))
