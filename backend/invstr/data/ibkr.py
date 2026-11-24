"""IBKR market-data source. Read-only: this module never places orders."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import TypeVar

from invstr.data.types import Bar, SourceUnavailable, SymbolRef

T = TypeVar("T")
CONNECT_TIMEOUT = 10
_CURRENCIES = {"USD", "CAD"}


def _duration(start: date, end: date) -> str:
    days = max((end - start).days + 1, 1)
    if days > 365:
        return f"{math.ceil(days / 365)} Y"
    return f"{days} D"


def _to_date(v) -> date:
    return v.date() if isinstance(v, datetime) else v


def _merge_adjusted(trades, adjusted, start: date, end: date) -> list[Bar]:
    """Merge TRADES (raw) with ADJUSTED_LAST (adj_close) bars within [start, end].

    Never substitutes the raw close: a missing/empty adjusted series, or one lacking
    any TRADES date in range, raises SourceUnavailable.
    """
    adj_by_date = {_to_date(b.date): b.close for b in adjusted}
    out: list[Bar] = []
    for b in trades:
        d = _to_date(b.date)
        if not (start <= d <= end):
            continue
        vals = (b.open, b.high, b.low, b.close)
        if any(v is None or math.isnan(v) for v in vals):
            continue
        a = adj_by_date.get(d)
        if a is None or math.isnan(a):
            raise SourceUnavailable(f"ibkr: no ADJUSTED_LAST bar for {d}")
        vol = b.volume if b.volume is not None and b.volume >= 0 else 0
        out.append(Bar(d, *map(float, vals), float(a), int(vol)))
    return out


class UnknownIbkrAccount(SourceUnavailable):
    """The requested account code is not managed by this login."""


@dataclass
class IbkrPortfolio:
    accounts: list[str]
    rows: list = field(default_factory=list)  # list[ImportRow]
    cash: dict[str, Decimal] = field(default_factory=dict)


class IbkrSource:
    name = "ibkr"

    def __init__(self, host: str, port: int, client_id: int):
        self.host, self.port, self.client_id = host, port, client_id

    # --- plumbing ---------------------------------------------------------
    def _run(self, work: Callable[[object], Awaitable[T]]) -> T:
        """Run one batch of work on a fresh event loop (safe from worker threads)."""
        from ib_async import IB

        loop = asyncio.new_event_loop()
        ib = None
        try:
            asyncio.set_event_loop(loop)
            ib = IB()

            async def go() -> T:
                await ib.connectAsync(
                    self.host, self.port, clientId=self.client_id, timeout=CONNECT_TIMEOUT, readonly=True
                )
                return await work(ib)

            return loop.run_until_complete(go())
        except SourceUnavailable:
            raise
        except Exception as e:  # refused, timeout, API errors
            raise SourceUnavailable(f"ibkr: {type(e).__name__}: {e}") from e
        finally:
            try:
                if ib is not None:
                    ib.disconnect()
            finally:
                asyncio.set_event_loop(None)
                loop.close()

    @staticmethod
    def _contract(ref: SymbolRef):
        from ib_async import Stock

        if ref.currency == "CAD":
            return Stock(ref.ticker, "SMART", "CAD", primaryExchange="TSE")
        return Stock(ref.ticker, "SMART", "USD")

    @staticmethod
    async def _hist(ib, contract, start: date, end: date, what: str):
        # ADJUSTED_LAST requires an empty endDateTime (now), so every request ends
        # "now" and covers start..today; callers trim to [start, end].
        return await ib.reqHistoricalDataAsync(
            contract,
            endDateTime="",
            durationStr=_duration(start, date.today()),
            barSizeSetting="1 day",
            whatToShow=what,
            useRTH=True,
            formatDate=1,
        )

    # --- BarSource --------------------------------------------------------
    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]:
        async def work(ib) -> list[Bar]:
            contract = self._contract(ref)
            raw = await self._hist(ib, contract, start, end, "TRADES")
            adj = await self._hist(ib, contract, start, end, "ADJUSTED_LAST")
            return _merge_adjusted(raw or [], adj or [], start, end)

        return self._run(work)

    def fetch_bars_many(self, refs: list[SymbolRef], start: date, end: date
                        ) -> dict[SymbolRef, list[Bar]]:
        """`fetch_bars` for several stocks over ONE connection; a stock whose requests fail
        is left out."""
        if not refs:
            return {}

        async def work(ib) -> dict[SymbolRef, list[Bar]]:
            out = {}
            for ref in refs:
                try:
                    contract = self._contract(ref)
                    raw = await self._hist(ib, contract, start, end, "TRADES")
                    adj = await self._hist(ib, contract, start, end, "ADJUSTED_LAST")
                    bars = _merge_adjusted(raw or [], adj or [], start, end)
                except Exception:  # noqa: BLE001, S112 -- this stock failed; others go on
                    continue
                if bars:
                    out[ref] = bars
            return out

        return self._run(work)

    def fetch_daily_many(self, refs: list[SymbolRef], start: date, end: date
                         ) -> dict[SymbolRef, list[tuple[date, float, float, int]]]:
        """Unadjusted daily (date, open, close, volume) of several stocks over ONE
        connection; a stock whose request fails is left out."""
        if not refs:
            return {}

        async def work(ib) -> dict[SymbolRef, list[tuple[date, float, float, int]]]:
            out = {}
            for ref in refs:
                try:
                    raw = await self._hist(ib, self._contract(ref), start, end, "TRADES")
                except Exception:  # noqa: BLE001, S112 -- this stock's request failed; others go on
                    continue
                rows = [(_to_date(b.date), float(b.open), float(b.close), int(max(b.volume or 0, 0)))
                        for b in raw or [] if start <= _to_date(b.date) <= end]
                if rows:
                    out[ref] = rows
            return out

        return self._run(work)

    def fetch_usd_cad(self, start: date, end: date) -> dict[date, Decimal]:
        from ib_async import Forex

        async def work(ib) -> dict[date, Decimal]:
            bars = await self._hist(ib, Forex("USDCAD"), start, end, "MIDPOINT")
            out: dict[date, Decimal] = {}
            for b in bars or []:
                d = _to_date(b.date)
                if start <= d <= end and b.close and b.close > 0:
                    out[d] = Decimal(str(round(float(b.close), 6)))
            return out

        return self._run(work)

    # --- extras -----------------------------------------------------------
    def search_symbols(self, q: str) -> list[SymbolRef]:
        async def work(ib) -> list[SymbolRef]:
            out: list[SymbolRef] = []
            for cd in await ib.reqMatchingSymbolsAsync(q) or []:
                c = cd.contract
                if c is None or c.secType != "STK" or c.currency not in _CURRENCIES:
                    continue
                out.append(
                    SymbolRef(c.symbol, c.currency, c.primaryExchange or "", c.conId or None)
                )
            return out

        return self._run(work)

    def read_portfolio(self, account_code: str | None) -> IbkrPortfolio:
        """Read-only: positions and cash of one IBKR account (never places orders)."""
        from invstr.paper.imports import ImportRow

        async def work(ib) -> IbkrPortfolio:
            accounts = list(ib.managedAccounts())
            if account_code is None and len(accounts) > 1:
                return IbkrPortfolio(accounts)
            code = account_code or (accounts[0] if accounts else "")
            if code not in accounts:
                raise UnknownIbkrAccount(f"unknown IBKR account {code}")
            rows = []
            for p in ib.positions(code):
                c = p.contract
                if c.secType != "STK" or c.currency not in _CURRENCIES or not p.position:
                    continue
                rows.append(ImportRow(c.symbol, c.primaryExchange or "", c.currency,
                                      Decimal(str(p.position)), Decimal(str(p.avgCost))))
            # accountValues() only caches the default account; ask for this one explicitly
            # (a read-only account-summary request).
            bal: dict[str, Decimal] = {}
            for v in await ib.accountSummaryAsync(code):
                if v.account == code and v.tag == "CashBalance" and v.currency in _CURRENCIES:
                    bal[v.currency] = Decimal(v.value)
            if not bal:
                raise SourceUnavailable(f"ibkr: no cash balances returned for account {code}")
            bal = {c: bal.get(c, Decimal(0)) for c in ("CAD", "USD")}
            return IbkrPortfolio(accounts, rows, bal)

        return self._run(work)

    def ping(self) -> bool:
        async def work(ib) -> bool:
            return ib.isConnected()

        try:
            return bool(self._run(work))
        except SourceUnavailable:
            return False
