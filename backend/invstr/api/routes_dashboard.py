from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.api.deps import AccountDep, SessionDep, fx_fresh_on, now_of, today_of
from invstr.api.schemas import (
    jsonable,
    open_position_views,
    pending_order_views,
    recent_closed_views,
    run_view,
)
from invstr.calendar import latest_completed_session, run_days
from invstr.data.store import last_close_on_or_before
from invstr.engine.daily_run import RUN_LOCK
from invstr.engine.signals import fundable_flags, visible_signals
from invstr.models import (
    Account,
    AccountSnapshot,
    CashEntry,
    HoldingPlan,
    Position,
    Run,
    Signal,
    Strategy,
    Symbol,
)
from invstr.money import cash, px
from invstr.paper.cash import CURRENCIES, balances, fx_charges_total, net_deposits_cad, reserved
from invstr.paper.plans import attention
from invstr.paper.valuation import account_value, since_start_pct
from invstr.strategy.rules import StrategyDef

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


def indicator_label(definition: dict) -> str:
    """What `indicator_value` is: the first buy rule's left operand, e.g. "RSI", "SMA 50", "Close"."""
    try:
        left = StrategyDef.model_validate(definition).buy_all[0].left
    except ValueError:
        return "Indicator"
    if left.kind != "indicator":
        return "Value"
    name = left.indicator
    if name == "rsi":
        return "RSI"
    if name in ("sma", "ema"):
        return f"{name.upper()} {left.params.get('period', 20)}"
    if name == "avg_volume":
        return f"Avg volume {left.params.get('period', 20)}"
    return name.capitalize()


def _signal_row(s: Session, sig: Signal, view, today, latest_run_date: date | None) -> dict:
    sym = s.get(Symbol, sig.symbol_id)
    st = s.get(Strategy, sig.strategy_id)
    sizing = view.sizing
    row = {
        "id": sig.id, "run_date": sig.run_date, "strategy_id": sig.strategy_id,
        "strategy_name": st.name, "symbol_id": sig.symbol_id, "ticker": sym.ticker,
        "currency": sym.currency, "exchange": sym.exchange,
        "indicator_label": indicator_label(st.definition), "side": sig.side, "close": sig.close,
        "indicator_value": sig.indicator_value, "rank_score": sig.rank_score,
        "late": sig.late, "status": sig.status, "position_id": sig.position_id,
        "fundable": view.fundable, "unfundable_reason": view.unfundable_reason,
        "cost_cad": view.cost_cad, "sizing": sizing,
        "suggested_shares": None if sizing is None else sizing.shares,
        "max_shares": None if sizing is None else min(sizing.by_risk, sizing.by_cap),
        "stop_price": None if sizing is None else sizing.stop_price,
        "run_days_ago": _run_days_ago(sig.run_date, latest_run_date),
    }
    if sig.side == "SELL" and sig.position_id is not None:
        pos = s.get(Position, sig.position_id)
        b = last_close_on_or_before(s, sig.symbol_id, today)
        last = px(b.close) if b is not None else sig.close
        row["shares"] = pos.shares
        row["suggested_shares"] = row["max_shares"] = pos.shares
        row["unrealized_pnl"] = cash((last - pos.avg_cost) * pos.shares)
    return row


def _recording_since(s: Session, runs: dict) -> date | None:
    starts = [s.scalar(select(func.min(CashEntry.date)))]
    starts.append(min(runs) if runs else None)
    starts = [x for x in starts if x is not None]
    return min(starts) if starts else None


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/status")
def status(request: Request, s: SessionDep):
    """App-wide status for the sidebar: gateway, latest run, run problems. Never pings."""
    monitor = request.app.state.monitor
    runs = _latest_runs(s)
    last_run = runs[max(runs)] if runs else None
    return jsonable({
        "ibkr_enabled": request.app.state.ibkr_enabled,
        "gateway": monitor.status if monitor is not None else None,
        "last_run": None if last_run is None else run_view(last_run),
        "running": RUN_LOCK.locked(),
        "problems": problems_for(runs, latest_completed_session(now_of(request)),
                                 _recording_since(s, runs)),
    })


def _today_change(s: Session, today: date, total: Decimal, *, account_id: int) -> Decimal:
    """Today's total less the previous snapshot's, net of deposits and withdrawals since."""
    prev = s.scalar(select(AccountSnapshot).where(
        AccountSnapshot.account_id == account_id, AccountSnapshot.date < today
    ).order_by(AccountSnapshot.date.desc()).limit(1))
    if prev is None:
        return Decimal("0.00")
    flows = net_deposits_cad(s, today, account_id=account_id) - prev.net_deposits_cad
    return cash(total - prev.total_cad - flows)


@router.get("/accounts/{account_id}/dashboard")
def dashboard(account_id: AccountDep, request: Request, s: SessionDep):
    today = today_of(request)
    val = account_value(s, today, account_id=account_id, fx_fresh_on=fx_fresh_on(request))
    net = net_deposits_cad(s, today, account_id=account_id)
    # The same since-start return as the Accounts list (live point for today included).
    change = since_start_pct(s, today, account_id=account_id, live=(val.total_cad, net))
    held_back = reserved(s, account_id=account_id)
    bal = balances(s, as_of=today, account_id=account_id)

    monitor = request.app.state.monitor
    # None until the scheduler's first check (or always, in Yahoo-only mode); never pings here
    gateway = monitor.status if monitor is not None else None

    runs = _latest_runs(s)
    last_run = runs[max(runs)] if runs else None

    sigs = visible_signals(s, account_id=account_id, today=today)
    views = fundable_flags(s, sigs, today, account_id=account_id)
    latest_run_date = last_run.market_date if last_run is not None else None
    rows = [_signal_row(s, sig, v, today, latest_run_date)
            for sig, v in zip(sigs, views, strict=True)]

    return jsonable({
        "account": {
            "total_cad": val.total_cad, "cad_cash": val.cad_cash, "usd_cash": val.usd_cash,
            "buying_power": {c: bal[c] - held_back[c] for c in CURRENCIES},
            "fx_fees_cad": fx_charges_total(s, account_id=account_id),
            "change_pct": cash(change or 0),
            "since_start_cad": cash(val.total_cad - net),
            "today_change_cad": _today_change(s, today, val.total_cad, account_id=account_id),
            "usd_cad": val.usd_cad if val.usd_cad > 0 else None, "stale_fx": val.stale_fx,
            "auto_trade": bool(s.scalar(select(Account.auto_trade).where(Account.id == account_id))),
        },
        "gateway": gateway,
        "ibkr_enabled": request.app.state.ibkr_enabled,
        "last_run": None if last_run is None else run_view(last_run),
        "problems": problems_for(runs, latest_completed_session(now_of(request)),
                                 _recording_since(s, runs)),
        "buy_signals": [r for r in rows if r["side"] == "BUY"],
        "sell_signals": [r for r in rows if r["side"] == "SELL"],
        "positions": open_position_views(s, today, account_id=account_id),
        "pending_orders": pending_order_views(s, account_id=account_id),
        "recent_closed": recent_closed_views(s, today, account_id=account_id),
        "plan_attention": attention(s, account_id, today),
        "plan_symbol_ids": list(s.scalars(select(HoldingPlan.symbol_id).where(
            HoldingPlan.account_id == account_id).order_by(HoldingPlan.symbol_id))),
    })
