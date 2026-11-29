"""Request bodies and JSON serialization. Money is always a string, never a float."""

from __future__ import annotations

import dataclasses
import math
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr import direction
from invstr.data.store import last_close_on_or_before
from invstr.day.orders import BracketRequest
from invstr.day.rules import StopSpec, TargetSpec
from invstr.engine.signals import sell_checks
from invstr.models import CashEntry, Order, Position, Run, Strategy, Symbol, Trade
from invstr.money import cash, px
from invstr.paper.orders import OrderRequest

Pct = Annotated[Decimal, Field(gt=0, le=100, allow_inf_nan=False)]
Positive = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
# A replay's starting cash in one currency (paper.replay.MAX_CASH; huge values overflow cash())
StartCash = Annotated[Decimal, Field(ge=0, le=10**9, allow_inf_nan=False)]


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


Price = Annotated[Decimal, Field(gt=0, lt=Decimal("1e9"), allow_inf_nan=False)]
# Fractional shares: more than 0, at most 4 decimal places.
Shares = Annotated[Decimal, Field(gt=0, lt=Decimal("1e12"), decimal_places=4, allow_inf_nan=False)]


class OrderBody(BaseModel):
    """An order ticket; the checks that need no database run in OrderRequest."""

    model_config = ConfigDict(extra="forbid")
    side: Literal["BUY", "SELL", "SHORT", "COVER"]
    symbol_id: int
    shares: Shares
    order_type: str = "MARKET"
    limit_price: Price | None = None
    tif: str = "DAY"
    stop_mode: str = "PCT"
    stop_value: Price | None = None
    position_id: int | None = None
    signal_id: int | None = None
    plan_step_id: int | None = None

    def to_request(self) -> OrderRequest:
        return OrderRequest(**self.model_dump())


class StopBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop_price: Price | None  # required: null clears the stop


class DaySettingsBody(BaseModel):
    """Partial day-trading settings; ranges are enforced by the accounts module (ValueError ->
    422), types here."""

    model_config = ConfigDict(extra="forbid")
    max_daily_loss_kind: str | None = None
    max_daily_loss_value: Annotated[Decimal, Field(lt=Decimal("1e9"), allow_inf_nan=False)] | None = None
    also_sell_on_loss_limit: StrictBool | None = None
    max_trades_per_day: StrictInt | None = None
    max_open_positions: StrictInt | None = None
    max_position_pct: Annotated[Decimal, Field(lt=Decimal("1e9"), allow_inf_nan=False)] | None = None
    no_buys_after: str | None = None
    slippage_pct: Annotated[Decimal, Field(lt=Decimal("1e9"), allow_inf_nan=False)] | None = None
    sell_at_close: StrictBool | None = None


class AccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=100)]
    platform: Annotated[str, Field(max_length=100)] = ""
    starting_cash_cad: Positive | None = None
    kind: Literal["INVESTING", "DAY"] = "INVESTING"
    starting_cash_usd: Positive | None = None  # day accounts
    day_settings: DaySettingsBody | None = None  # day accounts; omitted ones use the defaults

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("starting_cash_cad", "starting_cash_usd")
    @classmethod
    def _quantize(cls, v: Decimal | None) -> Decimal | None:
        return None if v is None else money(v)


_Num = Annotated[Decimal, Field(lt=Decimal("1e9"), allow_inf_nan=False)]


class AccountSettingsBody(BaseModel):
    """Partial update; ranges are enforced by update_account (ValueError -> 422)."""

    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(max_length=100)] | None = None
    platform: Annotated[str, Field(max_length=100)] | None = None
    risk_pct: _Num | None = None
    concentration_pct: _Num | None = None
    stop_pct: _Num | None = None
    commission_per_trade: _Num | None = None
    fx_fee_kind: str | None = None
    fx_fee_value: _Num | None = None
    strategy_ids: list[int] | None = None
    auto_trade: bool | None = None
    short_enabled: bool | None = None
    short_margin_pct: _Num | None = None
    borrow_fee_pct: _Num | None = None
    short_stop_pct: _Num | None = None
    max_short_pct: _Num | None = None
    watchlists_all: bool | None = None
    watchlist_ids: list[int] | None = None
    scan_on: bool | None = None
    scan_markets: list[Literal["US", "CA"]] | None = None
    scan_top_n: Annotated[int, Field(ge=1, le=50)] | None = None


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
    starting_cash_cad: Positive | None = None
    relogin_weekday: Annotated[int, Field(ge=0, le=6)] | None = None
    theme: str | None = None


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
        "id": o.id, "account_id": o.account_id, "strategy_id": o.strategy_id,
        "symbol_id": o.symbol_id,
        "ticker": sym.ticker if sym else None, "currency": sym.currency if sym else None,
        "side": o.side, "shares": o.shares, "order_type": o.order_type,
        "limit_price": o.limit_price, "tif": o.tif, "stop_mode": o.stop_mode,
        "stop_value": o.stop_value, "position_id": o.position_id, "signal_id": o.signal_id,
        "fill_on": o.fill_on, "status": o.status, "note": o.note, "created_at": o.created_at,
        "created_by": o.created_by, "reason": o.reason,
    }


def trade_view(t: Trade, sym: Symbol, pos: Position | None = None) -> dict:
    """`pos` (the trade's position) adds who opened it and why (`created_reason`: `reason`
    is already the trade's own SIGNAL / MANUAL / STOP)."""
    return {
        "id": t.id, "position_id": t.position_id, "side": t.side, "shares": t.shares,
        "price": t.price, "currency": t.currency, "fill_date": t.fill_date,
        "reason": t.reason, "commission": t.commission, "realized_pnl": t.realized_pnl,
        "fx_rate": t.fx_rate, "ticker": sym.ticker,
        "created_by": pos.created_by if pos else None, "created_reason": pos.reason if pos else None,
    }


def position_view(s: Session, pos: Position, sym: Symbol, today: date) -> dict:
    """Prices and P&L are in the symbol's own currency."""
    b = last_close_on_or_before(s, pos.symbol_id, today)
    last = px(b.close) if b is not None else None
    st = s.get(Strategy, pos.strategy_id) if pos.strategy_id is not None else None
    return {
        "id": pos.id, "source": pos.source, "strategy_id": pos.strategy_id,
        "strategy_name": st.name if st else None, "symbol_id": pos.symbol_id,
        "ticker": sym.ticker, "currency": sym.currency, "exchange": sym.exchange, "shares": pos.shares,
        "avg_cost": pos.avg_cost, "stop_price": pos.stop_price, "opened_on": pos.opened_on,
        "last_price": last, "direction": pos.direction, "collateral": pos.collateral,
        "borrow_fees_paid": borrow_fees_paid(s, pos),
        "market_value": None if last is None else direction.market_value(
            pos.direction, pos.shares, last),
        "unrealized_pnl": None if last is None else direction.unrealized(
            pos.direction, pos.shares, pos.avg_cost, last),
        "created_by": pos.created_by, "reason": pos.reason,
    }


def borrow_fees_paid(s: Session, pos: Position) -> Decimal:
    """The positive total of the position's BORROW_FEE entries (0 for a long)."""
    if pos.direction != direction.SHORT:
        return Decimal("0.00")
    paid = -sum(s.scalars(select(CashEntry.amount).where(
        CashEntry.account_id == pos.account_id, CashEntry.position_id == pos.id,
        CashEntry.kind == "BORROW_FEE")), Decimal(0))
    return cash(paid)


def open_position_views(s: Session, today: date, *, account_id: int) -> list[dict]:
    rows = s.execute(
        select(Position, Symbol).join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.status == "OPEN", Position.account_id == account_id)
        .order_by(Position.id)
    ).all()
    checks = sell_checks(s, account_id, today)
    return [{**position_view(s, p, sym, today), "sell_check": checks.get(p.id, [])}
            for p, sym in rows]


def pending_order_views(s: Session, *, account_id: int) -> list[dict]:
    rows = s.execute(
        select(Order, Symbol).join(Symbol, Symbol.id == Order.symbol_id)
        .where(Order.status == "PENDING", Order.account_id == account_id).order_by(Order.id)
    ).all()
    return [order_view(o, sym) for o, sym in rows]


def recent_closed_views(s: Session, today: date, *, account_id: int, days: int = 7) -> list[dict]:
    """Sells and covers (stops, signals, manual) of the account in the last `days` days,
    newest first."""
    rows = s.execute(
        select(Trade, Symbol, Position)
        .join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == account_id, Trade.side.in_(direction.CLOSING_SIDES),
               Trade.fill_date >= today - timedelta(days=days))
        .order_by(Trade.fill_date.desc(), Trade.id.desc())
    ).all()
    return [trade_view(t, sym, pos) for t, sym, pos in rows]


def finite(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(x) else x


class ImportRowBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: Annotated[str, Field(min_length=1, max_length=20)]
    exchange: Annotated[str, Field(max_length=50)] = ""
    currency: Annotated[str, Field(max_length=10)]
    shares: Annotated[Decimal, Field(allow_inf_nan=False, lt=Decimal("1e12"))]
    avg_cost: Annotated[Decimal, Field(allow_inf_nan=False, lt=Decimal("1e9"))]
    symbol_id: int | None = None  # a symbol already resolved by search; wins over ticker


class ImportPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv: str | None = None
    rows: list[ImportRowBody] | None = None

    @model_validator(mode="after")
    def _one_source(self):
        if (self.csv is None) == (self.rows is None):
            raise ValueError("give either csv or rows")
        return self


class IbkrImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_code: Annotated[str, Field(min_length=1, max_length=50)] | None = None


class WealthsimpleImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv: Annotated[str, Field(min_length=1, max_length=5_000_000)]
    account: Annotated[str, Field(min_length=1, max_length=50)] | None = None


class ImportCommitRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol_id: int
    shares: Shares
    avg_cost: Price


class ImportCash(BaseModel):
    model_config = ConfigDict(extra="forbid")
    CAD: Annotated[Decimal, Field(ge=0, lt=Decimal("1e12"), allow_inf_nan=False)] = Decimal(0)
    USD: Annotated[Decimal, Field(ge=0, lt=Decimal("1e12"), allow_inf_nan=False)] = Decimal(0)


WsRef = Annotated[str, Field(pattern=r"^wealthsimple:.+$", max_length=80)]


class ImportCommitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[ImportCommitRow]
    cash: ImportCash = ImportCash()
    replace: bool = False
    external_ref: WsRef | None = None  # links the account to the real one it came from


class WsFileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv: Annotated[str, Field(min_length=1, max_length=5_000_000)]


class WsBulkItem(BaseModel):
    """One Wealthsimple account: into `account_id`, or a new account called `name`."""
    model_config = ConfigDict(extra="forbid")
    ref: WsRef
    account_id: int | None = None
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    rows: list[ImportCommitRow]
    cash: ImportCash = ImportCash()
    replace: bool = False

    @model_validator(mode="after")
    def _target(self):
        if (self.account_id is None) == (self.name is None):
            raise ValueError("give either account_id or name")
        if len({r.symbol_id for r in self.rows}) != len(self.rows):
            raise ValueError("duplicate symbol in rows")
        return self


class WsBulkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: Annotated[list[WsBulkItem], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def _distinct(self):
        if len({i.ref for i in self.items}) != len(self.items):
            raise ValueError("each Wealthsimple account can appear once")
        ids = [i.account_id for i in self.items if i.account_id is not None]
        if len(set(ids)) != len(ids):
            raise ValueError("two Wealthsimple accounts can't go into the same account")
        return self


class BracketBody(BaseModel):
    """A day-trading bracket ticket. No shares means: size from the account's risk per trade."""

    model_config = ConfigDict(extra="forbid")
    symbol_id: int
    shares: Shares | None = None
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_price: Price | None = None
    stop: StopSpec
    target: TargetSpec = TargetSpec()
    strategy_id: int | None = None
    note: Annotated[str, Field(max_length=200)] = ""
    side: Literal["BUY", "SHORT"] = "BUY"

    def to_request(self) -> BracketRequest:
        return BracketRequest(
            symbol_id=self.symbol_id, shares=self.shares, risk_sized=self.shares is None,
            order_type=self.order_type, limit_price=self.limit_price, stop=self.stop,
            target=self.target, strategy_id=self.strategy_id, note=self.note, side=self.side)


class ReplayBody(BaseModel):
    """Start a replay: the strategy's kind picks days (DAY) or months and cash (INVESTING)."""
    model_config = ConfigDict(extra="forbid")
    strategy_id: int
    days: int | None = None  # DAY strategies; default DEFAULT_DAYS
    months: int | None = None  # INVESTING strategies; default DEFAULT_MONTHS
    stocks: Literal["STRATEGY", "BROADER"] | None = None  # old form: mapped to the choice
    cash_cad: StartCash | None = None
    cash_usd: StartCash | None = None
    account_id: int | None = None  # copy this account's settings (and stock choice)
    # The stock choice; what's left out comes from account_id's choice or the defaults.
    watchlists_all: bool | None = None
    watchlist_ids: list[int] | None = None
    scan_on: bool | None = None
    scan_markets: list[Literal["US", "CA"]] | None = None
    scan_top_n: int | None = Field(default=None, ge=1, le=50)
    broader: bool | None = None


class StrategyCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["INVESTING", "DAY"] = "INVESTING"
    definition: dict


class StrategyUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    definition: dict | None = None
    active: bool | None = None


class StrategyTestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    starting_cash_cad: Positive | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("name can't be blank")
        return v and v.strip()

    @field_validator("starting_cash_cad")
    @classmethod
    def _quantize(cls, v: Decimal | None) -> Decimal | None:
        return None if v is None else money(v)
