from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from invstr.data.ibkr import IbkrSource, UnknownIbkrAccount
from invstr.data.types import SourceUnavailable


def pos(sym, qty, avg, ccy="USD", sec="STK", exch="NASDAQ"):
    return NS(position=qty, avgCost=avg,
              contract=NS(symbol=sym, secType=sec, currency=ccy, primaryExchange=exch))


class FakeIb:
    def __init__(self, accounts, no_cash=()):
        self._accounts = accounts
        self.no_cash = no_cash

    def managedAccounts(self):
        return self._accounts

    def positions(self, account):
        return [pos("AAPL", 10, 150.5), pos("SHOP", 2.5, 100, "CAD", exch="TSE"),
                pos("ESZ6", 1, 5000, "USD", sec="FUT"), pos("EUR", 3, 1, "EUR")]

    def accountValues(self, account):
        # the account-updates cache only holds the default account's values
        return []

    async def accountSummaryAsync(self, account=""):
        self.summary_for = account
        if account in self.no_cash:
            return [NS(account=account, tag="NetLiquidation", currency="CAD", value="1000")]
        v = lambda tag, ccy, val, acct=account: NS(account=acct, tag=tag, currency=ccy, value=val)
        return [v("CashBalance", "CAD", "12.34"), v("CashBalance", "USD", "56.78"),
                v("CashBalance", "BASE", "99"), v("CashBalance", "USD", "1", "OTHER"),
                v("NetLiquidation", "CAD", "1000")]


def source(accounts, monkeypatch, no_cash=()):
    src = IbkrSource("h", 1, 20)

    async def go(work):
        return await work(FakeIb(accounts, no_cash))

    import asyncio
    monkeypatch.setattr(src, "_run", lambda work: asyncio.run(go(work)))
    return src


def test_ibkr_read_portfolio_multi_account_asks(monkeypatch):
    src = source(["U1", "U2"], monkeypatch)
    pf = src.read_portfolio(None)
    assert pf.accounts == ["U1", "U2"] and pf.rows == []


def test_ibkr_read_portfolio_reads_stocks_and_cash(monkeypatch):
    pf = source(["U1", "U2"], monkeypatch).read_portfolio("U2")
    assert [(r.ticker, r.currency, r.shares, r.avg_cost) for r in pf.rows] == [
        ("AAPL", "USD", Decimal(10), Decimal("150.5")),
        ("SHOP", "CAD", Decimal("2.5"), Decimal(100))]
    assert pf.cash == {"CAD": Decimal("12.34"), "USD": Decimal("56.78")}
    only = source(["U1"], monkeypatch).read_portfolio(None)
    assert len(only.rows) == 2
    with pytest.raises(UnknownIbkrAccount, match="unknown IBKR account ZZ"):
        source(["U1"], monkeypatch).read_portfolio("ZZ")


def test_ibkr_account_without_cash_rows_is_an_error(monkeypatch):
    with pytest.raises(SourceUnavailable, match="no cash balances"):
        source(["U1", "U2"], monkeypatch, no_cash=("U2",)).read_portfolio("U2")
