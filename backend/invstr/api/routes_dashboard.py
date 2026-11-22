from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.api.deps import SessionDep, today_of
from invstr.api.schemas import (
    auto_closed_views,
    jsonable,
    open_position_views,
    pending_order_views,
    run_view,
)
from invstr.app_settings import get_app_settings
from invstr.calendar import run_days
from invstr.data.store import last_close_on_or_before
from invstr.engine.signals import fundable_flags
from invstr.models import AccountSnapshot, Position, Run, Signal, Strategy, Symbol
from invstr.money import cash, px
from invstr.paper.valuation import account_value, twr

router = APIRouter(prefix="/api")

PROBLEM_RUN_DAYS = 10


def _latest_runs(s: Session) -> dict:
    """Latest attempt (highest id) per market date."""
    out = {}
    for r in s.scalars(select(Run).order_by(Run.id)):
        out[r.market_date] = r
    return out


def problems_for(runs: dict, today) -> list[str]:
    window = run_days(today - timedelta(days=21), today)[-PROBLEM_RUN_DAYS:]
    out = []
    for d in window:
        r = runs.get(d)
        if r is None or r.status == "OK":
            continue
        detail = f": {r.message}" if r.message else ""
        label = {"FAILED": "run failed", "PARTIAL": "run incomplete"}.get(r.status, r.status)
        out.append(f"{d.isoformat()} {label}{detail}")
    return out


def _signal_row(s: Session, sig: Signal, view, today) -> dict:
    sym = s.get(Symbol, sig.symbol_id)
    st = s.get(Strategy, sig.strategy_id)
    row = {
        "id": sig.id, "run_date": sig.run_date, "strategy_id": sig.strategy_id,
        "strategy_name": st.name, "symbol_id": sig.symbol_id, "ticker": sym.ticker,
        "currency": sym.currency, "side": sig.side, "close": sig.close,
        "indicator_value": sig.indicator_value, "rank_score": sig.rank_score,
        "late": sig.late, "status": sig.status, "position_id": sig.position_id,
        "fundable": view.fundable, "cost_cad": view.cost_cad, "sizing": view.sizing,
    }
    if sig.side == "SELL" and sig.position_id is not None:
        pos = s.get(Position, sig.position_id)
        b = last_close_on_or_before(s, sig.symbol_id, today)
        last = px(b.close) if b is not None else sig.close
        row["shares"] = pos.shares
        row["unrealized_pnl"] = cash((last - pos.avg_cost) * pos.shares)
    return row


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/dashboard")
def dashboard(request: Request, s: SessionDep):
    today = today_of(request)
    settings = get_app_settings(s)
    val = account_value(s, today)
    first = s.scalar(select(func.min(AccountSnapshot.date)))
    change = twr(s, first, today) * 100 if first is not None else Decimal(0)
    positions = open_position_views(s, today)

    monitor = request.app.state.monitor
    gateway = monitor.status or monitor.check()

    runs = _latest_runs(s)
    last_run = runs[max(runs)] if runs else None

    sigs = list(s.scalars(
        select(Signal).where(Signal.status == "NEW")
        .order_by(Signal.rank_score.desc(), Signal.id)))
    views = fundable_flags(s, sigs, today, settings)
    rows = [_signal_row(s, sig, v, today) for sig, v in zip(sigs, views, strict=True)]

    return jsonable({
        "account": {
            "total_cad": val.total_cad, "cad_cash": val.cad_cash, "usd_cash": val.usd_cash,
            "change_pct": cash(change), "open_count": len(positions),
            "usd_cad": val.usd_cad if val.usd_cad > 0 else None, "stale_fx": val.stale_fx,
        },
        "gateway": gateway,
        "last_run": None if last_run is None else run_view(last_run),
        "problems": problems_for(runs, today),
        "buy_signals": [r for r in rows if r["side"] == "BUY"],
        "sell_signals": [r for r in rows if r["side"] == "SELL"],
        "auto_closed": auto_closed_views(s, today),
        "positions": positions,
        "pending_orders": pending_order_views(s),
    })
