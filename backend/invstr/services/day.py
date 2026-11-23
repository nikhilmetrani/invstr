"""Day-trading views shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.accounts import get_account
from invstr.api.schemas import jsonable
from invstr.calendar import TORONTO
from invstr.day import indicators
from invstr.day.data import load_minutes, resample
from invstr.day.limits import day_bounds
from invstr.day.live import live_state, symbol_history
from invstr.day.orders import BracketRequest, estimate_bracket, place_bracket
from invstr.day.replay import replay_day, replay_result
from invstr.day.scan import scan_rows as day_scan_rows
from invstr.models import Account, DayOrder, DayReplay, IntradayBar, Symbol
from invstr.money import qty_str

NOT_DAY = "this is not a day-trading account"
__all__ = ["day_accounts", "intraday_view", "live_state", "order_view", "preview_bracket", "replay_day",
           "replay_detail", "replay_rows", "require_day", "scan_rows"]


def require_day(s: Session, account_id: int) -> Account:
    """The DAY account; LookupError when unknown, ValueError for another kind."""
    acc = get_account(s, account_id)
    if acc.kind != "DAY":
        raise ValueError(NOT_DAY)
    return acc


def day_accounts(s: Session) -> list[dict]:
    """The owner's day-trading accounts (never the hidden REPLAY ones)."""
    return [{"id": a.id, "name": a.name, "auto_trade": a.auto_trade}
            for a in s.scalars(select(Account).where(Account.kind == "DAY").order_by(Account.id))]


def order_view(o: DayOrder, sym: Symbol) -> dict:
    return jsonable({
        "id": o.id, "account_id": o.account_id, "strategy_id": o.strategy_id,
        "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency, "side": o.side,
        "shares": qty_str(o.shares), "order_type": o.order_type, "limit_price": o.limit_price,
        "stop": o.stop, "target": o.target, "position_id": o.position_id, "status": o.status,
        "placed_at": o.placed_at, "fill_after": o.fill_after, "filled_at": o.filled_at,
        "reason": o.reason, "note": o.note, "created_by": o.created_by})


def preview_bracket(s: Session, account_id: int, req: BracketRequest, *, at: datetime) -> dict:
    """What a bracket buy placed at `at` would be: shares, estimated cost, stop, target and the
    money at risk, or why it is refused. Runs the placing code and rolls it back: never writes.
    LookupError for an unknown stock."""
    out = {"refused": None, "shares": None, "est_cost_cad": None, "stop": None, "target": None,
           "risk_cad": None, "warnings": []}
    try:
        order = place_bracket(s, account_id, req, at=at)
        est = estimate_bracket(s, order, at=at)
    except ValueError as e:
        return {**out, "refused": str(e)}
    finally:
        s.rollback()
    return {**out, "shares": qty_str(est.shares), "est_cost_cad": est.est_cost_cad,
            "stop": est.stop, "target": est.target, "risk_cad": est.risk_cad,
            "warnings": est.warnings}


def scan_rows(s: Session, day: date) -> list[dict]:
    return jsonable(day_scan_rows(s, day))


def replay_rows(s: Session) -> list[dict]:
    """Every replay, newest first, with its results."""
    ids = s.scalars(select(DayReplay.id).order_by(DayReplay.id.desc()))
    return [replay_result(s, i) for i in list(ids)]


def replay_detail(s: Session, replay_id: int) -> dict:
    return replay_result(s, replay_id)


REL_VOLUME_DAYS = 14
OPENING_RANGE_MINUTES = 5


def _f(x) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), 4)


def intraday_view(s: Session, sym: Symbol, day: date | None, bar_minutes: int) -> dict:
    """One session of a stock's stored intraday bars (default the latest stored) with VWAP,
    the 5-minute opening range and relative volume (14 days; null until history exists).
    ValueError for a bar size other than 1 or 5 and when no bars are stored."""
    if bar_minutes not in (1, 5):
        raise ValueError("bar_minutes must be 1 or 5")
    if day is None:
        last = s.scalar(select(func.max(IntradayBar.ts)).where(IntradayBar.symbol_id == sym.id))
        if last is None:
            raise ValueError(f"no intraday bars are stored for {sym.ticker}")
        day = last.replace(tzinfo=UTC).astimezone(TORONTO).date()
    start, end = day_bounds(day)
    df = load_minutes(s, sym.id, start, end)
    if df.empty:
        raise ValueError(f"no intraday bars are stored for {sym.ticker} on {day}")
    history, _ = symbol_history(s, day, sym, REL_VOLUME_DAYS)
    if bar_minutes != 1:
        df = resample(df, bar_minutes)
        history = None if history is None else resample(history, bar_minutes)
    vwap = indicators.vwap(df)
    rel = indicators.relative_volume(df, history, REL_VOLUME_DAYS)
    orh = indicators.opening_range_high(df, OPENING_RANGE_MINUTES).dropna()
    orl = indicators.opening_range_low(df, OPENING_RANGE_MINUTES).dropna()
    bars = []
    for ts, r in df.iterrows():
        bars.append({"ts": ts.isoformat() + "Z", "time": ts.tz_localize("UTC").tz_convert(TORONTO)
                     .strftime("%H:%M"), "open": _f(r["open"]), "high": _f(r["high"]),
                     "low": _f(r["low"]), "close": _f(r["close"]), "volume": int(r["volume"]),
                     "vwap": _f(vwap[ts]), "rel_volume": _f(rel[ts])})
    return {"symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "date": day.isoformat(), "bar_minutes": bar_minutes,
            "source": str(df["source"].iloc[-1]), "bars": bars,
            "opening_range": {"minutes": OPENING_RANGE_MINUTES,
                              "high": _f(orh.iloc[0]) if len(orh) else None,
                              "low": _f(orl.iloc[0]) if len(orl) else None}}
