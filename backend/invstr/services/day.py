"""Day-trading views shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import day_settings, get_account
from invstr.api.schemas import jsonable
from invstr.day.data import local_date
from invstr.day.limits import NO_RATE, latest_price
from invstr.day.live import _scan, live_state
from invstr.day.orders import (
    BracketRequest,
    _estimated_stop,
    _or_minutes,
    fill_after_for,
    place_bracket,
)
from invstr.day.replay import replay_day, replay_result
from invstr.models import Account, DayOrder, DayReplay, Symbol
from invstr.money import D, cash, px, qty_str
from invstr.paper.valuation import fx_on_or_before

NOT_DAY = "this is not a day-trading account"
__all__ = ["day_accounts", "live_state", "order_view", "preview_bracket", "replay_day",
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
    except ValueError as e:
        s.rollback()
        return {**out, "refused": str(e)}
    try:
        sym = s.get(Symbol, order.symbol_id)
        settings = day_settings(s, account_id)
        price = order.limit_price if order.order_type == "LIMIT" else latest_price(s, sym.id, at)
        fill_after = fill_after_for(sym.currency, at)
        fx = fx_on_or_before(s, local_date(at))
        rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else None)
        if rate is None:  # place_bracket refuses a USD stock with no rate first
            raise ValueError(NO_RATE)
        fill = px(price * (1 + settings.slippage_pct / 100))  # what the engine fills at
        stop = _estimated_stop(s, req, sym, fill, at, fill_after,
                               _or_minutes(s, req.strategy_id))
        target = None
        spec = order.target or {"kind": "NONE"}
        if spec["kind"] == "PCT":
            target = px(fill * (1 + D(spec["pct"]) / 100))
        elif spec["kind"] == "R":
            target = px(fill + D(spec["r"]) * (fill - stop))
        elif spec["kind"] == "LEVEL":
            out["warnings"].append("the target is a price level; it is set when the order fills")
        if order.stop["kind"] == "LEVEL":
            out["warnings"].append("the stop is a price level; it is set when the order fills")
        commission = cash(get_account(s, account_id).commission_per_trade)
        cost = cash((fill * order.shares + commission) * rate)
        return {**out, "shares": qty_str(order.shares), "est_cost_cad": cost, "stop": stop,
                "target": target, "risk_cad": cash((fill - stop) * order.shares * rate)}
    finally:
        s.rollback()


def scan_rows(s: Session, day: date) -> list[dict]:
    return jsonable(_scan(s, day))


def replay_rows(s: Session) -> list[dict]:
    """Every replay, newest first, with its results."""
    ids = s.scalars(select(DayReplay.id).order_by(DayReplay.id.desc()))
    return [replay_result(s, i) for i in list(ids)]


def replay_detail(s: Session, replay_id: int) -> dict:
    return replay_result(s, replay_id)
