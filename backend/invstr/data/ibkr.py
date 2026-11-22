"""IBKR market-data source. Read-only: this module never places orders."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time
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
        return await ib.reqHistoricalDataAsync(
            contract,
            endDateTime=datetime.combine(end, time(23, 59, 59)),
            durationStr=_duration(start, end),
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
            adj_by_date = {_to_date(b.date): b.close for b in (adj or [])}
            out: list[Bar] = []
            for b in raw or []:
                d = _to_date(b.date)
                if not (start <= d <= end):
                    continue
                vals = (b.open, b.high, b.low, b.close)
                if any(v is None or math.isnan(v) for v in vals):
                    continue
                a = adj_by_date.get(d, b.close)
                if a is None or math.isnan(a):
                    a = b.close
                vol = b.volume if b.volume is not None and b.volume >= 0 else 0
                out.append(Bar(d, *map(float, vals), float(a), int(vol)))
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

    def ping(self) -> bool:
        async def work(ib) -> bool:
            return ib.isConnected()

        try:
            return bool(self._run(work))
        except SourceUnavailable:
            return False
