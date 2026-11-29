"""Shared setup for paper-engine tests."""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal

from invstr.data.store import FxResult, ensure_bars
from invstr.data.types import Bar
from invstr.models import CashEntry, Position, Strategy, Symbol, Trade
from invstr.money import D, cash, px
from invstr.strategy.rules import SEED_RSI_DEF
from tests.fakes import FakeSource

FRI = date(2026, 11, 20)
MON = date(2026, 11, 23)
TUE = date(2026, 11, 24)


def fx_for(d: date, rate: str = "1.40") -> FxResult:
    return FxResult(D(rate), d, False, "fake")


def symbol(s, ticker: str, currency: str = "CAD") -> Symbol:
    sym = Symbol(ticker=ticker, currency=currency, exchange="", name=ticker)
    s.add(sym)
    s.flush()
    return sym


def strategy(s, name: str) -> Strategy:
    st = Strategy(name=name, definition=copy.deepcopy(SEED_RSI_DEF), active=True)
    s.add(st)
    s.flush()
    return st


def bar(d: date, open_: float, low: float | None = None, close: float | None = None,
        high: float | None = None) -> Bar:
    close = open_ if close is None else close
    low = min(open_, close) - 1 if low is None else low
    high = max(open_, close) + 1 if high is None else high
    return Bar(d, open_, high, low, close, close, 1000)


def load_bars(s, sym: Symbol, bars: list[Bar]) -> None:
    """Load bars through the real cache path (ensure_bars + FakeSource)."""
    src = FakeSource("fake", bars={sym.ticker: bars})
    ensure_bars(s, sym, max(b.date for b in bars), [src])


def hold(s, sym: Symbol, shares: int, price: str, on: date = FRI,
         strategy_id: int | None = None, stop_pct: str = "10",
         account_id: int = 1) -> Position:
    """An existing OPEN position bought earlier, with its cash already paid."""
    p = px(D(price))
    pos = Position(
        account_id=account_id, strategy_id=strategy_id, symbol_id=sym.id, shares=shares, avg_cost=p,
        stop_price=px(p * (1 - D(stop_pct) / 100)), opened_on=on, status="OPEN",
    )
    s.add(pos)
    s.add(CashEntry(account_id=account_id, date=on, currency=sym.currency,
                   amount=-cash(p * shares), kind="BUY"))
    s.flush()
    return pos


def cash_entry(s, currency: str, amount: str, on: date = FRI, kind: str = "FX_CONVERT",
               account_id: int = 1) -> None:
    s.add(CashEntry(account_id=account_id, date=on, currency=currency, amount=cash(Decimal(amount)), kind=kind))
    s.flush()


def short(s, sym: Symbol, shares: str, price: str, collateral: str, *, stop: str | None = None,
          on: date = FRI, account_id: int = 1) -> Position:
    """An OPEN short as a SHORT fill leaves it: opening trade, SHORT cash entry, collateral."""
    pos = Position(account_id=account_id, symbol_id=sym.id, shares=D(shares), avg_cost=px(D(price)),
                   stop_price=None if stop is None else px(D(stop)), opened_on=on, status="OPEN",
                   direction="SHORT", collateral=cash(D(collateral)))
    s.add(pos)
    s.flush()
    tr = Trade(position_id=pos.id, side="SHORT", shares=D(shares), price=px(D(price)),
               currency=sym.currency, fill_date=on, reason="MANUAL", commission=D("0.00"),
               buy_commission_alloc=D("0.00"), realized_pnl=D("0.00"), fx_rate=D(1))
    s.add(tr)
    s.flush()
    s.add(CashEntry(account_id=account_id, date=on, currency=sym.currency,
                    amount=cash(D(shares) * D(price)), kind="SHORT", trade_id=tr.id,
                    position_id=pos.id))
    s.flush()
    return pos
