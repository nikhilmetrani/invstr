from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.api.deps import SessionDep, fx_fresh_on, now_of, today_of
from invstr.api.schemas import (
    auto_closed_views,
    jsonable,
    open_position_views,
    pending_order_views,
    run_view,
)
from invstr.app_settings import get_app_settings
from invstr.calendar import latest_completed_session, run_days
from invstr.data.store import last_close_on_or_before
from invstr.engine.signals import fundable_flags
from invstr.models import AccountSnapshot, CashEntry, Position, Run, Signal, Strategy, Symbol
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


def problems_for(runs: dict, latest: date | None, since: date | None) -> list[str]:
    """Problems among the last 10 run days up to `latest` (the latest completed session).

    `since` is when the app started recording (days before it are not "missed")."""
    if latest is None:
        return []
    window = run_days(latest - timedelta(days=21), latest)[-PROBLEM_RUN_DAYS:]
    out = []
    for d in window:
        r = runs.get(d)
        if r is None:
            if since is not None and d >= since:
                out.append(f"missed: {d.isoformat()} not processed yet")
            continue
        if r.status != "OK":
            detail = f": {r.message}" if r.message else ""
            label = {"FAILED": "run failed", "PARTIAL": "run incomplete"}.get(r.status, r.status)
            out.append(f"{d.isoformat()} {label}{detail}")
        if r.late:
            out.append(f"caught up late: {d.isoformat()}")
    return out


def _run_days_ago(d: date, latest: date | None) -> int | None:
    """Run days from `d` to the latest run's market date (0 = same day)."""
    if latest is None or d > latest:
        return None if latest is None else 0
    return len(run_days(d, latest)) - 1


def _signal_row(s: Session, sig: Signal, view, today, latest_run_date: date | None) -> dict:
    sym = s.get(Symbol, sig.symbol_id)
    st = s.get(Strategy, sig.strategy_id)
    row = {
        "id": sig.id, "run_date": sig.run_date, "strategy_id": sig.strategy_id,
        "strategy_name": st.name, "symbol_id": sig.symbol_id, "ticker": sym.ticker,
        "currency": sym.currency, "side": sig.side, "close": sig.close,
        "indicator_value": sig.indicator_value, "rank_score": sig.rank_score,
        "late": sig.late, "status": sig.status, "position_id": sig.position_id,
        "fundable": view.fundable, "unfundable_reason": view.unfundable_reason,
        "cost_cad": view.cost_cad, "sizing": view.sizing,
        "run_days_ago": _run_days_ago(sig.run_date, latest_run_date),
    }
    if sig.side == "SELL" and sig.position_id is not None:
        pos = s.get(Position, sig.position_id)
        b = last_close_on_or_before(s, sig.symbol_id, today)
        last = px(b.close) if b is not None else sig.close
        row["shares"] = pos.shares
        row["unrealized_pnl"] = cash((last - pos.avg_cost) * pos.shares)
    return row


def _stale_sell(s: Session, sig: Signal) -> bool:
    """A SELL signal whose position is gone or no longer OPEN (safety net)."""
    if sig.side != "SELL":
        return False
    pos = s.get(Position, sig.position_id) if sig.position_id is not None else None
    return pos is None or pos.status != "OPEN"


def _recording_since(s: Session, runs: dict) -> date | None:
    starts = [s.scalar(select(func.min(CashEntry.date)))]
    starts.append(min(runs) if runs else None)
    starts = [x for x in starts if x is not None]
    return min(starts) if starts else None


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/dashboard")
def dashboard(request: Request, s: SessionDep):
    today = today_of(request)
    settings = get_app_settings(s)
    val = account_value(s, today, fx_fresh_on=fx_fresh_on(request))
    first = s.scalar(select(func.min(AccountSnapshot.date)))
    change = twr(s, first, today) * 100 if first is not None else Decimal(0)
    positions = open_position_views(s, today)

    monitor = request.app.state.monitor
    # None until the scheduler's first check (or always, in Yahoo-only mode); never pings here
    gateway = monitor.status if monitor is not None else None

    runs = _latest_runs(s)
    last_run = runs[max(runs)] if runs else None

    sigs = [sig for sig in s.scalars(
        select(Signal).where(Signal.status == "NEW")
        .order_by(Signal.rank_score.desc(), Signal.id))
        if not _stale_sell(s, sig)]
    views = fundable_flags(s, sigs, today, settings)
    latest_run_date = last_run.market_date if last_run is not None else None
    rows = [_signal_row(s, sig, v, today, latest_run_date)
            for sig, v in zip(sigs, views, strict=True)]

    return jsonable({
        "account": {
            "total_cad": val.total_cad, "cad_cash": val.cad_cash, "usd_cash": val.usd_cash,
            "change_pct": cash(change), "open_count": len(positions),
            "usd_cad": val.usd_cad if val.usd_cad > 0 else None, "stale_fx": val.stale_fx,
        },
        "gateway": gateway,
        "ibkr_enabled": request.app.state.ibkr_enabled,
        "last_run": None if last_run is None else run_view(last_run),
        "problems": problems_for(runs, latest_completed_session(now_of(request)),
                                 _recording_since(s, runs)),
        "buy_signals": [r for r in rows if r["side"] == "BUY"],
        "sell_signals": [r for r in rows if r["side"] == "SELL"],
        "auto_closed": auto_closed_views(s, today),
        "positions": positions,
        "pending_orders": pending_order_views(s),
    })
