from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class DecimalText(TypeDecorator):
    """Decimal stored as exact TEXT."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(value if isinstance(value, Decimal) else Decimal(str(value)))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class Base(DeclarativeBase):
    pass


class Symbol(Base):
    __tablename__ = "symbols"
    __table_args__ = (UniqueConstraint("ticker", "currency"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String)
    exchange: Mapped[str] = mapped_column(String, default="")
    currency: Mapped[str] = mapped_column(String)  # USD | CAD
    con_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String, default="")


class Watchlist(Base):
    __tablename__ = "watchlists"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    watchlist_id: Mapped[int] = mapped_column(ForeignKey("watchlists.id"), primary_key=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), primary_key=True)


class Strategy(Base):
    __tablename__ = "strategies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Bar(Base):
    __tablename__ = "bars"
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    adj_close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String)


class FxRate(Base):
    __tablename__ = "fx_rates"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    usd_cad: Mapped[Decimal] = mapped_column(DecimalText)
    source: Mapped[str] = mapped_column(String)


class CashEntry(Base):
    __tablename__ = "cash_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String)
    amount: Mapped[Decimal] = mapped_column(DecimalText)
    kind: Mapped[str] = mapped_column(String)  # DEPOSIT|BUY|SELL|FX_CONVERT|FX_CHARGE|COMMISSION
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id"), nullable=True)
    note: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    shares: Mapped[int] = mapped_column(Integer)
    avg_cost: Mapped[Decimal] = mapped_column(DecimalText)
    stop_price: Mapped[Decimal] = mapped_column(DecimalText)
    opened_on: Mapped[date] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String, default="OPEN")  # OPEN|CLOSED


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"))
    side: Mapped[str] = mapped_column(String)  # BUY|SELL
    shares: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(DecimalText)
    currency: Mapped[str] = mapped_column(String)
    fill_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String)  # SIGNAL|MANUAL|STOP
    commission: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    realized_pnl: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fx_rate: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(1))


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("run_date", "strategy_id", "symbol_id", "side"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[date] = mapped_column(Date)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id"))
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    side: Mapped[str] = mapped_column(String)
    close: Mapped[Decimal] = mapped_column(DecimalText)
    indicator_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank_score: Mapped[float] = mapped_column(Float)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String, default="NEW")  # NEW|ACTED|SKIPPED|SUPERSEDED
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    side: Mapped[str] = mapped_column(String)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id"), nullable=True)
    rank_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_pct: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    concentration_pct: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fill_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default="PENDING")
    note: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AccountSnapshot(Base):
    __tablename__ = "account_snapshots"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    total_cad: Mapped[Decimal] = mapped_column(DecimalText)
    net_deposits_cad: Mapped[Decimal] = mapped_column(DecimalText)
    usd_cad: Mapped[Decimal] = mapped_column(DecimalText)
    stale_fx: Mapped[bool] = mapped_column(Boolean, default=False)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    market_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String)  # OK|PARTIAL|FAILED
    sources: Mapped[list] = mapped_column(JSON, default=list)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    missing_symbols: Mapped[list] = mapped_column(JSON, default=list)
    message: Mapped[str] = mapped_column(String, default="")


class SettingKV(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)
