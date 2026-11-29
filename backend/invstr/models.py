from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false,
    func,
    text,
    true,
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
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)  # NULL = owner, "claude"
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str] = mapped_column(String, default="INVESTING",
                                      server_default="INVESTING")  # INVESTING|DAY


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


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    platform: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    risk_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal("1.0"))
    concentration_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal("10.0"))
    stop_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(10))
    commission_per_trade: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    fx_fee_kind: Mapped[str] = mapped_column(String, default="PCT")  # PCT|FIXED
    fx_fee_value: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal("1.5"))
    # The real account this one was imported from, e.g. "wealthsimple:H22766705"; NULL otherwise.
    external_ref: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    auto_trade: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    kind: Mapped[str] = mapped_column(String, default="INVESTING",
                                      server_default="INVESTING")  # INVESTING|DAY|REPLAY
    # The stocks its strategies may buy: its watchlists (every one, including later ones, when
    # watchlists_all) plus, with scan_on, the top scan_top_n morning scan picks per market.
    watchlists_all: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    watchlist_ids: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    scan_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    scan_markets: Mapped[list] = mapped_column(JSON, default=lambda: ["US", "CA"],
                                               server_default='["US","CA"]')
    scan_top_n: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    # Short selling (off by default): margin held, borrow fee per year, stop and size caps.
    short_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    short_margin_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(50),
                                                      server_default="50")
    borrow_fee_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal("3.0"),
                                                    server_default="3.0")
    short_stop_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(10),
                                                    server_default="10")
    max_short_pct: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True,
                                                          default=Decimal(30), server_default="30")


class AccountStrategy(Base):
    __tablename__ = "account_strategies"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id"), primary_key=True)


class AccountFlow(Base):
    """Non-cash value flows (position imports) that TWR must not count as performance."""

    __tablename__ = "account_flows"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    date: Mapped[date] = mapped_column(Date)
    amount_cad: Mapped[Decimal] = mapped_column(DecimalText)
    kind: Mapped[str] = mapped_column(String)  # IMPORT|REIMPORT
    note: Mapped[str] = mapped_column(String, default="")


class CashEntry(Base):
    __tablename__ = "cash_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String)
    amount: Mapped[Decimal] = mapped_column(DecimalText)
    kind: Mapped[str] = mapped_column(String)  # DEPOSIT|BUY|SELL|SHORT|COVER|BORROW_FEE|FX_CONVERT|FX_CHARGE|COMMISSION
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id"), nullable=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    note: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    shares: Mapped[Decimal] = mapped_column(DecimalText)  # 4 decimal places (fractional)
    avg_cost: Mapped[Decimal] = mapped_column(DecimalText)
    stop_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    opened_on: Mapped[date] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String, default="OPEN")  # OPEN|CLOSED|REPLACED
    source: Mapped[str] = mapped_column(String, default="APP")  # APP|IMPORT
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)  # NULL = owner, "claude"
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # naive UTC
    direction: Mapped[str] = mapped_column(String, default="LONG", server_default="LONG")
    # SHORT only: margin held against the short, in the stock's currency.
    collateral: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"))
    side: Mapped[str] = mapped_column(String)  # BUY|SELL|SHORT|COVER
    shares: Mapped[Decimal] = mapped_column(DecimalText)
    price: Mapped[Decimal] = mapped_column(DecimalText)
    currency: Mapped[str] = mapped_column(String)
    fill_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String)  # SIGNAL|MANUAL|STOP
    commission: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    realized_pnl: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    fx_rate: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(1))
    buy_commission_alloc: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    # SELL only: the position's avg_cost at the sell (NULL on buys and Plan 1 sells)
    avg_cost: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    # Day trades only: the fill time, naive UTC (NULL for daily trades)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (
        Index("uq_signals_buy", "run_date", "strategy_id", "symbol_id",
              unique=True, sqlite_where=text("side IN ('BUY','SHORT') AND replay_id IS NULL")),
        Index("uq_signals_sell", "run_date", "strategy_id", "position_id",
              unique=True, sqlite_where=text("side IN ('SELL','COVER') AND replay_id IS NULL")),
        Index("uq_replay_signals_buy", "replay_id", "run_date", "strategy_id", "symbol_id",
              unique=True, sqlite_where=text("side IN ('BUY','SHORT') AND replay_id IS NOT NULL")),
        Index("uq_replay_signals_sell", "replay_id", "run_date", "strategy_id", "position_id",
              unique=True, sqlite_where=text("side IN ('SELL','COVER') AND replay_id IS NOT NULL")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[date] = mapped_column(Date)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id"))
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    side: Mapped[str] = mapped_column(String)
    close: Mapped[Decimal] = mapped_column(DecimalText)
    indicator_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank_score: Mapped[float] = mapped_column(Float)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String, default="NEW")  # NEW|SUPERSEDED
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    # Set on signals a replay wrote; live code only reads replay_id IS NULL.
    replay_id: Mapped[int | None] = mapped_column(ForeignKey("day_replays.id"), nullable=True)


class SignalAction(Base):
    """What one account did with a signal (signals themselves are account-agnostic)."""

    __tablename__ = "signal_actions"
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String)  # ACTED|SKIPPED
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    side: Mapped[str] = mapped_column(String)  # BUY|SELL|SHORT|COVER
    shares: Mapped[Decimal] = mapped_column(DecimalText)
    order_type: Mapped[str] = mapped_column(String, default="MARKET")  # MARKET|LIMIT
    limit_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    tif: Mapped[str] = mapped_column(String, default="DAY")  # DAY|GTC
    stop_mode: Mapped[str] = mapped_column(String, default="NONE")  # PCT|PRICE|NONE
    stop_value: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id"), nullable=True)
    rank_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fill_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default="PENDING")  # PENDING|FILLED|CANCELLED|EXPIRED
    note: Mapped[str] = mapped_column(String, default="")
    plan_step_id: Mapped[int | None] = mapped_column(ForeignKey("plan_steps.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)  # NULL = owner, "claude"
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    trigger: Mapped[str | None] = mapped_column(String, nullable=True)  # NULL|MARGIN_CALL
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AccountSnapshot(Base):
    __tablename__ = "account_snapshots"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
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


class HoldingPlan(Base):
    """A plan for one stock in one account: caps, a hard exit price, thesis exits, steps, reviews."""

    __tablename__ = "holding_plans"
    __table_args__ = (UniqueConstraint("account_id", "symbol_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    max_value_cad: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    max_loss_cad: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    exit_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))


class PlanExit(Base):
    """A thesis exit: a text the owner ticks (hit_on) when it happens."""

    __tablename__ = "plan_exits"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("holding_plans.id"))
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(String)
    hit_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class PlanStep(Base):
    __tablename__ = "plan_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("holding_plans.id"))
    position: Mapped[int] = mapped_column(Integer)
    amount_kind: Mapped[str] = mapped_column(String)  # SHARES|CAD
    amount: Mapped[Decimal] = mapped_column(DecimalText)
    trigger: Mapped[dict] = mapped_column(JSON)  # PRICE|RULES|DATE|EVENT, see paper/plans.py
    status: Mapped[str] = mapped_column(String, default="WAITING")  # WAITING|READY|ORDERED|DONE|SKIPPED
    ready_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)


class PlanReview(Base):
    __tablename__ = "plan_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("holding_plans.id"))
    on: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(String, default="")
    done_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    outcome: Mapped[str] = mapped_column(String, default="")


class PlanEvent(Base):
    __tablename__ = "plan_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("holding_plans.id"))
    date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(String, default="")


class ResearchNote(Base):
    """A research note on one stock (all accounts), saved by Claude through MCP."""
    __tablename__ = "research_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)  # naive UTC
    stance: Mapped[str] = mapped_column(String)  # BULLISH|NEUTRAL|BEARISH
    summary: Mapped[str] = mapped_column(String)
    key_dates: Mapped[list] = mapped_column(JSON, default=list)  # [{date, text}]
    risks: Mapped[list] = mapped_column(JSON, default=list)  # [str]
    sources: Mapped[list] = mapped_column(JSON, default=list)  # [{title, url}]
    context: Mapped[str] = mapped_column(String, default="")
    created_by: Mapped[str] = mapped_column(String, default="claude")
    reason: Mapped[str] = mapped_column(String, default="")


class OutsideCache(Base):
    """Yahoo data for the stock page, one row per stock and part (company, analysts, news,
    related). Never read by the engine; `ok=False` marks a failed fetch (retried after the TTL)."""
    __tablename__ = "outside_cache"
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), primary_key=True)
    part: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict | list] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)  # naive UTC
    ok: Mapped[bool] = mapped_column(Boolean, default=True)


class ClaudeAction(Base):
    """One applied (confirmed) change made through the Claude connection."""
    __tablename__ = "claude_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)  # naive UTC
    tool: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    strategy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class DayAccountSettings(Base):
    __tablename__ = "day_account_settings"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    max_daily_loss_kind: Mapped[str] = mapped_column(String, default="PCT")  # CAD|PCT
    max_daily_loss_value: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(2))
    also_sell_on_loss_limit: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false())
    max_trades_per_day: Mapped[int] = mapped_column(Integer, default=10)
    max_open_positions: Mapped[int] = mapped_column(Integer, default=5)
    max_position_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(25))
    no_buys_after: Mapped[str] = mapped_column(String, default="15:30")  # HH:MM Toronto
    slippage_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal("0.05"))
    sell_at_close: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # When a sell_at_close change takes effect: the next close (a session date).
    sell_at_close_from: Mapped[date | None] = mapped_column(Date, nullable=True)


class IntradayBar(Base):
    __tablename__ = "intraday_bars"
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)  # naive UTC, minute start
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String)


class DayDailyBar(Base):
    """Daily prices fetched by replays to rank stocks in play (open, close, volume only),
    kept apart from `bars` so a stock never gets a short investing history."""
    __tablename__ = "day_daily_bars"
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String)


class DayOrder(Base):
    __tablename__ = "day_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    side: Mapped[str] = mapped_column(String)  # BUY|SELL|SHORT|COVER
    shares: Mapped[Decimal] = mapped_column(DecimalText)
    order_type: Mapped[str] = mapped_column(String)  # MARKET|LIMIT
    limit_price: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    stop: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    target: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        String, default="PENDING")  # PENDING|FILLED|CANCELLED|REFUSED
    placed_at: Mapped[datetime] = mapped_column(DateTime)
    fill_after: Mapped[datetime] = mapped_column(DateTime)  # the bar it may fill on or after
    filled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)
    note: Mapped[str] = mapped_column(String, default="")
    reason: Mapped[str | None] = mapped_column(String, nullable=True)  # SELL: MANUAL|RULE|LIMIT


class DayEvent(Base):
    __tablename__ = "day_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    symbol_id: Mapped[int | None] = mapped_column(ForeignKey("symbols.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String)  # BUY|SELL|SHORT|COVER|SKIP|LIMIT|SCAN|DATA|INFO
    text: Mapped[str] = mapped_column(String)


class DayScan(Base):
    __tablename__ = "day_scans"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date)
    market: Mapped[str] = mapped_column(String)  # US|CA
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    rank: Mapped[int] = mapped_column(Integer)
    gap_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    rel_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String, default="")
    side: Mapped[str] = mapped_column(String, default="UP", server_default="UP")  # UP|DOWN


class DayReplay(Base):
    __tablename__ = "day_replays"
    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # a REPLAY account
    days: Mapped[int] = mapped_column(Integer)
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default="QUEUED")  # QUEUED|RUNNING|DONE|FAILED|STOPPED
    progress: Mapped[int] = mapped_column(Integer, default=0)  # overall %, all phases
    message: Mapped[str] = mapped_column(String, default="")
    step_done: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the current step's count
    step_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    step_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    kind: Mapped[str] = mapped_column(String, default="DAY", server_default="DAY")  # DAY|INVESTING
    stocks: Mapped[str] = mapped_column(String, default="STRATEGY",
                                        server_default="STRATEGY")  # STRATEGY|BROADER (old rows)
    # The stocks it replays, like an account's choice: its watchlists (every one when
    # watchlists_all), with scan_on each day's top scan_top_n picks per market rebuilt from
    # past prices, and with broader the S&P 500 + TSX 60.
    watchlists_all: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    watchlist_ids: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    scan_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    scan_markets: Mapped[list] = mapped_column(JSON, default=lambda: ["US", "CA"],
                                               server_default='["US","CA"]')
    scan_top_n: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    broader: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    definition: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the strategy's, at start
    months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cash_cad: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    cash_usd: Mapped[Decimal | None] = mapped_column(DecimalText, nullable=True)
    source_note: Mapped[str] = mapped_column(String, default="")
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SettingKV(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)
