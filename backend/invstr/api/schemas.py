"""Request bodies and JSON serialization. Money is always a string, never a float."""

from __future__ import annotations

import dataclasses
import math
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.data.store import last_close_on_or_before
from invstr.models import Order, Position, Run, Strategy, Symbol, Trade
from invstr.money import cash, px

Pct = Annotated[Decimal, Field(gt=0, le=100, allow_inf_nan=False)]
Positive = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]


def money(v: Decimal) -> Decimal:
    """cash() as a validator step: out-of-range amounts become a 422, not a 500."""
    try:
        v = cash(v)
    except InvalidOperation as e:
        raise ValueError("amount out of range") from e
    if v <= 0:
        raise ValueError("amount rounds to zero")
    return v


def jsonable(x):
    """Recursively convert Decimal -> str, date/datetime -> ISO, dataclasses -> dict."""
    if isinstance(x, Decimal):
        return str(x)
    if isinstance(x, datetime):
        return x.isoformat()
    if isinstance(x, date):
        return x.isoformat()
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return jsonable(dataclasses.asdict(x))
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    return x


# --- requests -------------------------------------------------------------------------------


class ActBody(BaseModel):
    risk_pct: Pct | None = None
    concentration_pct: Pct | None = None


class ManualOrderBody(ActBody):
    symbol_id: int
    side: Literal["BUY", "SELL"]
    position_id: int | None = None


class DepositBody(BaseModel):
    amount_cad: Positive

    @field_validator("amount_cad")
    @classmethod
    def _quantize(cls, v: Decimal) -> Decimal:
        return money(v)


class ConvertBody(BaseModel):
    from_ccy: Literal["CAD", "USD"]
    to_ccy: Literal["CAD", "USD"]
    amount: Positive
    amount_is: Literal["from", "to"] = "from"

    @field_validator("amount")
    @classmethod
    def _quantize(cls, v: Decimal) -> Decimal:
        return money(v)

    @model_validator(mode="after")
    def _distinct(self):
        if self.from_ccy == self.to_ccy:
            raise ValueError("convert requires one CAD and one USD side")
        return self


class WatchlistBody(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


TICKER_MAX = 20


class SymbolBody(BaseModel):
    ticker: Annotated[str, Field(min_length=1, max_length=TICKER_MAX)]
    currency: Literal["CAD", "USD"]
    exchange: str = ""
    con_id: int | None = None

    @field_validator("ticker")
    @classmethod
    def _norm(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("ticker must not be blank")
        return v


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    risk_pct: Pct | None = None
    concentration_pct: Pct | None = None
    stop_pct: Annotated[Decimal, Field(gt=0, lt=100, allow_inf_nan=False)] | None = None
    fx_charge_pct: Annotated[Decimal, Field(ge=0, lt=100, allow_inf_nan=False)] | None = None
    commission_per_trade: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)] | None = None
    starting_cash_cad: Positive | None = None
    relogin_weekday: Annotated[int, Field(ge=0, le=6)] | None = None


# --- views ----------------------------------------------------------------------------------


def run_view(r: Run) -> dict:
    def utc(d: datetime | None) -> str | None:
        return None if d is None else d.isoformat() + "Z"  # stored as naive UTC

    return {
        "id": r.id, "market_date": r.market_date, "started_at": utc(r.started_at),
        "finished_at": utc(r.finished_at), "status": r.status, "sources": r.sources,
        "late": r.late, "missing_symbols": r.missing_symbols, "message": r.message,
    }


def order_view(o: Order, sym: Symbol | None = None) -> dict:
    return {
        "id": o.id, "strategy_id": o.strategy_id, "symbol_id": o.symbol_id,
        "ticker": sym.ticker if sym else None, "currency": sym.currency if sym else None,
        "side": o.side, "position_id": o.position_id, "signal_id": o.signal_id,
        "risk_pct": o.risk_pct, "concentration_pct": o.concentration_pct,
        "fill_on": o.fill_on, "status": o.status, "note": o.note,
        "created_at": o.created_at,
    }


def trade_view(t: Trade, sym: Symbol) -> dict:
    return {
        "id": t.id, "position_id": t.position_id, "side": t.side, "shares": t.shares,
        "price": t.price, "currency": t.currency, "fill_date": t.fill_date,
        "reason": t.reason, "commission": t.commission, "realized_pnl": t.realized_pnl,
        "fx_rate": t.fx_rate, "ticker": sym.ticker,
    }


def position_view(s: Session, pos: Position, sym: Symbol, today: date) -> dict:
    """Prices and P&L are in the symbol's own currency."""
    b = last_close_on_or_before(s, pos.symbol_id, today)
    last = px(b.close) if b is not None else None
    st = s.get(Strategy, pos.strategy_id) if pos.strategy_id is not None else None
    return {
        "id": pos.id, "strategy_id": pos.strategy_id,
        "strategy_name": st.name if st else "Manual", "symbol_id": pos.symbol_id,
        "ticker": sym.ticker, "currency": sym.currency, "shares": pos.shares,
        "avg_cost": pos.avg_cost, "stop_price": pos.stop_price, "opened_on": pos.opened_on,
        "last_price": last,
        "market_value": None if last is None else cash(last * pos.shares),
        "unrealized_pnl": None if last is None else cash((last - pos.avg_cost) * pos.shares),
    }


def open_position_views(s: Session, today: date) -> list[dict]:
    rows = s.execute(
        select(Position, Symbol).join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.status == "OPEN").order_by(Position.id)
    ).all()
    return [position_view(s, p, sym, today) for p, sym in rows]


def pending_order_views(s: Session) -> list[dict]:
    rows = s.execute(
        select(Order, Symbol).join(Symbol, Symbol.id == Order.symbol_id)
        .where(Order.status == "PENDING").order_by(Order.id)
    ).all()
    return [order_view(o, sym) for o, sym in rows]


def auto_closed_views(s: Session, today: date, days: int = 7) -> list[dict]:
    rows = s.execute(
        select(Trade, Symbol)
        .join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Trade.reason == "STOP", Trade.fill_date >= today - timedelta(days=days))
        .order_by(Trade.fill_date.desc(), Trade.id.desc())
    ).all()
    return [trade_view(t, sym) for t, sym in rows]


def finite(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(x) else x
