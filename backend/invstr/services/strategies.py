"""Strategy and comparison rows, shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from invstr.account_stocks import watchlist_symbols
from invstr.accounts import (
    create_account,
    set_account_strategies,
    unique_account_name,
    update_account,
)
from invstr.api.schemas import jsonable
from invstr.app_settings import get_app_settings
from invstr.day.scan import definition as day_definition
from invstr.day.text import describe_day_strategy
from invstr.models import (
    Account,
    AccountSnapshot,
    AccountStrategy,
    Position,
    Strategy,
    Symbol,
    Trade,
)
from invstr.paper.cash import deposit
from invstr.paper.metrics import cumulative_returns, max_drawdown, pct, trade_stats
from invstr.paper.valuation import account_value, fx_on_or_before, holdings_value_cad
from invstr.replays.common import START_CASH
from invstr.strategies import get_strategy, is_locked
from invstr.strategy.text import describe_strategy


def _open_value_cad(s, positions: list[Position], d: date) -> Decimal | None:
    """Market value in CAD of `positions` at the latest USD rate; None if a USD one has no rate."""
    fx = fx_on_or_before(s, d)
    held = [(p, p.shares, s.get(Symbol, p.symbol_id).currency) for p in positions]
    return holdings_value_cad(s, held, d, None if fx is None else fx.rate)


def _trades(s, *where) -> list[Trade]:
    return list(s.scalars(select(Trade).join(Position, Position.id == Trade.position_id)
                          .where(*where).order_by(Trade.id)))


def _account_stocks(s, acc: Account) -> dict:
    """An account the strategy is assigned to, with the stocks it may buy: its watchlist stocks
    (`stocks`) and whether its morning scan adds picks (`scan_on`, up to `scan_top_n` a
    market)."""
    return {"id": acc.id, "name": acc.name, "stocks": len(watchlist_symbols(s, acc)),
            "scan_on": acc.scan_on, "scan_top_n": acc.scan_top_n}


def strategy_row(s, st: Strategy, today: date) -> dict:
    accounts = s.scalars(
        select(Account).join(AccountStrategy, AccountStrategy.account_id == Account.id)
        .where(AccountStrategy.strategy_id == st.id, Account.kind != "REPLAY")
        .order_by(Account.id)).all()
    live = Position.account_id.in_(select(Account.id).where(Account.kind != "REPLAY"))
    open_pos = list(s.scalars(select(Position).where(
        Position.strategy_id == st.id, Position.status == "OPEN", live)))
    row = {"id": st.id, "name": st.name, "kind": st.kind, "definition": st.definition,
            "active": st.active, "archived": st.archived,
            "locked": is_locked(s, st.id), "created_by": st.created_by, "reason": st.reason,
            "accounts": [_account_stocks(s, acc) for acc in accounts],
            "stats": trade_stats(_trades(s, Position.strategy_id == st.id, live)),
            "open_value_cad": _open_value_cad(s, open_pos, today)}
    if st.kind == "DAY":
        row["rules_text"] = describe_day_strategy(st.definition)
    return row


def describe_rules(kind: str, definition: dict) -> str:
    """Plain-words rules of a strategy of either kind."""
    return describe_day_strategy(definition) if kind == "DAY" else describe_strategy(definition)


def strategy_rows(s, *, archived: bool, today: date, kind: str | None = "INVESTING") -> list[dict]:
    """Strategy rows; `kind` None means every kind."""
    q = select(Strategy).where(Strategy.archived == archived).order_by(Strategy.id)
    if kind is not None:
        q = q.where(Strategy.kind == kind)
    return jsonable([strategy_row(s, st, today) for st in s.scalars(q)])


def _trades_per_day(s, account_id: int) -> str | None:
    """Buys per trading day: the account's BUY trades over its snapshot days from the first buy
    on; None without buys."""
    buys = list(s.scalars(select(Trade.fill_date).join(Position, Position.id == Trade.position_id)
                          .where(Position.account_id == account_id, Trade.side == "BUY")))
    if not buys:
        return None
    first = min(buys)
    days = s.scalar(select(func.count()).select_from(AccountSnapshot).where(
        AccountSnapshot.account_id == account_id, AccountSnapshot.date >= first))
    return str((Decimal(len(buys)) / max(days or 0, 1)).quantize(Decimal("0.01")))


def _compare_row(s, acc: Account) -> dict:
    snaps = list(s.scalars(select(AccountSnapshot).where(AccountSnapshot.account_id == acc.id)
                           .order_by(AccountSnapshot.date)))
    names = list(s.scalars(select(Strategy.name).join(
        AccountStrategy, AccountStrategy.strategy_id == Strategy.id)
        .where(AccountStrategy.account_id == acc.id).order_by(Strategy.id)))
    stats = trade_stats(_trades(s, Position.account_id == acc.id, Position.strategy_id.is_not(None)))
    row = {"account_id": acc.id, "name": acc.name, "strategies": names,
           "auto_trade": acc.auto_trade, "series": [], "return_pct": None,
           "max_drawdown_pct": None, "stats": stats, "invested_pct": None}
    if not snaps:
        return row
    series = cumulative_returns([(x.date, x.total_cad, x.net_deposits_cad) for x in snaps])
    last = snaps[-1]
    row["series"] = [{"date": d, "return_pct": pct(r)} for d, r in series]
    row["return_pct"] = pct(series[-1][1])
    row["max_drawdown_pct"] = max_drawdown(series)
    if last.total_cad > 0:
        try:
            v = account_value(s, last.date, account_id=acc.id)
            # gross exposure: longs plus the shorts' size (holdings_cad nets a short off)
            gross = v.holdings_cad - 2 * v.short_cad
            row["invested_pct"] = pct(gross / last.total_cad * 100)
        except RuntimeError:  # USD holdings and no stored rate
            pass
    return row


def compare_rows(s, *, include_all: bool, today: date, kind: str = "INVESTING") -> list[dict]:
    """Comparison rows of the INVESTING or DAY accounts (never REPLAY); DAY rows add
    `trades_per_day`."""
    q = select(Account).where(Account.kind == kind).order_by(Account.id)
    if not include_all:
        q = q.where(Account.auto_trade.is_(True))
    rows = [_compare_row(s, a) for a in s.scalars(q)]
    if kind == "DAY":
        for row in rows:
            row["trades_per_day"] = _trades_per_day(s, row["account_id"])
    return jsonable(rows)


class StrategyNotRunnable(ValueError):
    """An archived or paused strategy cannot be tested."""


def strategy_test_plan(s, strategy_id: int, *, name: str | None = None,
                       starting_cash_cad: Decimal | None = None) -> tuple[Strategy, str, Decimal]:
    """(strategy, account name, starting cash) a test would use. Raises LookupError for an
    unknown strategy and StrategyNotRunnable for an archived or paused one."""
    st = get_strategy(s, strategy_id)
    if st.archived:
        raise StrategyNotRunnable("this strategy is archived; restore it first")
    if not st.active:
        raise StrategyNotRunnable("this strategy is paused; resume it first")
    cash_cad = starting_cash_cad or get_app_settings(s).starting_cash_cad
    return st, unique_account_name(s, name or st.name), cash_cad


def start_strategy_test(s, strategy_id: int, *, name: str | None = None,
                        starting_cash_cad: Decimal | None = None, today: date) -> Account:
    """A new paper test account running only this strategy, auto trading on. Flushes."""
    st, acc_name, cash_cad = strategy_test_plan(s, strategy_id, name=name,
                                                starting_cash_cad=starting_cash_cad)
    acc = create_account(s, acc_name, platform="Paper test", starting_cash_cad=cash_cad, on=today)
    set_account_strategies(s, acc.id, [st.id])
    update_account(s, acc.id, auto_trade=True)
    return acc


def start_day_test(s, strategy_id: int, *, name: str | None = None, today: date
                   ) -> tuple[Account, bool]:
    """"Run it live": a new DAY account (C$25,000 and US$25,000, the day settings defaults)
    running only this DAY strategy, auto trading on, with the morning scan in the strategy's
    markets (and no watchlists). A paused strategy is activated (the
    click is explicit intent); returns (account, activated). LookupError for an unknown
    strategy, StrategyNotRunnable for an archived one or one that is not a DAY strategy.
    Flushes."""
    st = get_strategy(s, strategy_id)
    if st.kind != "DAY":
        raise StrategyNotRunnable("only day-trading strategies run live")
    if st.archived:
        raise StrategyNotRunnable("this strategy is archived; restore it first")
    activated = not st.active
    st.active = True
    acc = create_account(s, unique_account_name(s, name or st.name), platform="Day test",
                         kind="DAY")
    for ccy, amount in START_CASH:
        deposit(s, amount, today, "Starting paper cash", account_id=acc.id, currency=ccy)
    set_account_strategies(s, acc.id, [st.id])
    update_account(s, acc.id, auto_trade=True, scan_markets=list(day_definition(st).markets))
    return acc, activated
