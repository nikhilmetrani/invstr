"""IBKR intraday bars and scanner. Read-only connection; never places orders."""

from __future__ import annotations

import asyncio
import math
import time
from datetime import date, datetime
from typing import Literal

from invstr.data.ibkr import IbkrSource
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    CLOSE,
    TORONTO,
    UTC,
    MinuteBar,
    ScanHit,
    day_chunks,
    in_regular_hours,
)

_BAR_SIZES = {1: "1 min", 5: "5 mins"}
_LOCATIONS = {"US": "STK.US.MAJOR", "CA": "STK.CA"}
_SCAN_CODES = {
    "UP": (("TOP_PERC_GAIN", "IBKR top % gainer"), ("HOT_BY_VOLUME", "IBKR most active")),
    "DOWN": (("TOP_PERC_LOSE", "IBKR top % loser"), ("HOT_BY_VOLUME", "IBKR most active")),
}
DELAYED, LIVE = 3, 1
REQUEST_TIMEOUT = 30.0  # seconds one gateway request may take (ib_async's async calls never time out)
SPAN_DAYS = 7  # calendar days of 1-minute bars per request (IBKR allows up to a week)


class RequestStalled(Exception):
    """The gateway took the whole request timeout and gave nothing back."""


def _check_stalled(raw, started: float) -> None:
    """ib_async answers an expired request with an empty result (after cancelling it); an
    empty result that took the whole timeout is a stall, not "no bars"."""
    if not raw and time.monotonic() - started >= REQUEST_TIMEOUT * 0.9:
        raise RequestStalled("ibkr: the gateway didn't answer in time")


def parse_bars(raw, day: date) -> list[MinuteBar]:
    """ib_async BarData (UTC datetimes) -> regular-hours MinuteBars of `day`, naive UTC."""
    out: list[MinuteBar] = []
    for b in raw or []:
        vals = (b.open, b.high, b.low, b.close)
        if any(v is None or math.isnan(v) for v in vals):
            continue
        d = b.date
        ts = d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d
        ts = ts.replace(second=0, microsecond=0)
        if not in_regular_hours(ts) or ts.replace(tzinfo=UTC).astimezone(TORONTO).date() != day:
            continue
        vol = b.volume if b.volume is not None and b.volume >= 0 else 0
        out.append(MinuteBar(ts, *map(float, vals), int(vol)))
    return out


def scan_hits(rows, reason: str) -> list[ScanHit]:
    """ib_async ScanData rows -> hits (IBKR gives no gap or relative volume)."""
    out: list[ScanHit] = []
    for r in rows or []:
        c = r.contractDetails.contract
        if c.secType != "STK":
            continue
        name = getattr(r.contractDetails, "longName", "") or ""
        out.append(ScanHit(c.symbol, c.currency, c.primaryExchange or "", None, None, reason,
                           name if isinstance(name, str) else ""))
    return out


def merge_scans(scans: list[list[ScanHit]], limit: int) -> list[ScanHit]:
    """Merge scans in order, deduped by (ticker, currency); reasons of repeats are joined."""
    merged: dict[tuple[str, str], ScanHit] = {}
    for hits in scans:
        for h in hits:
            key = (h.ticker, h.currency)
            if key in merged:
                old = merged[key]
                if h.reason not in old.reason:
                    merged[key] = ScanHit(old.ticker, old.currency, old.exchange, old.gap_pct,
                                          old.rel_volume, f"{old.reason}, {h.reason}",
                                          old.name or h.name)
            else:
                merged[key] = h
    return list(merged.values())[:limit]


class IbkrIntraday(IbkrSource):
    """Intraday history and scanner over the read-only gateway connection."""

    def __init__(self, host: str, port: int, client_id: int):
        super().__init__(host, port, client_id)
        self.last_market_data_type: int | None = None

    def max_history_days(self, bar_minutes: int) -> int:
        return 60

    async def _minutes(self, ib, ref: SymbolRef, day: date, size: str) -> list[MinuteBar]:
        contract = self._contract(ref)
        end = datetime.combine(day, CLOSE, tzinfo=TORONTO)
        for mdt in (DELAYED, LIVE):  # delayed first, then live where the account has it
            ib.reqMarketDataType(mdt)
            started = time.monotonic()
            raw = await ib.reqHistoricalDataAsync(
                contract, endDateTime=end, durationStr="1 D", barSizeSetting=size,
                whatToShow="TRADES", useRTH=True, formatDate=2, timeout=REQUEST_TIMEOUT,
            )
            _check_stalled(raw, started)
            bars = parse_bars(raw, day)
            if bars:
                self.last_market_data_type = mdt
                return bars
        return []

    def fetch_minutes(self, ref: SymbolRef, day: date, bar_minutes: int = 1) -> list[MinuteBar]:
        size = _BAR_SIZES.get(bar_minutes)
        if size is None:
            raise SourceUnavailable(f"ibkr: unsupported bar size {bar_minutes}")
        return self._run(lambda ib: self._minutes(ib, ref, day, size))

    def fetch_minutes_many(self, refs: list[SymbolRef], day: date, bar_minutes: int = 1
                           ) -> dict[SymbolRef, list[MinuteBar] | SourceUnavailable]:
        """`fetch_minutes` for several stocks over ONE gateway connection. A stock whose
        request fails gets its SourceUnavailable in the result; a failed connection raises
        SourceUnavailable for the whole batch."""
        size = _BAR_SIZES.get(bar_minutes)
        if size is None:
            err = SourceUnavailable(f"ibkr: unsupported bar size {bar_minutes}")
            return dict.fromkeys(refs, err)
        if not refs:
            return {}

        async def work(ib) -> dict[SymbolRef, list[MinuteBar] | SourceUnavailable]:
            out: dict[SymbolRef, list[MinuteBar] | SourceUnavailable] = {}
            for ref in refs:
                try:
                    out[ref] = await self._minutes(ib, ref, day, size)
                except RequestStalled as e:  # the gateway isn't answering: don't wait N more times
                    raise SourceUnavailable(str(e)) from e
                except Exception as e:  # noqa: BLE001 -- API error for this stock, reported in the result
                    out[ref] = SourceUnavailable(f"ibkr: {type(e).__name__}: {e}")
            return out

        return self._run(work)

    async def _span(self, ib, ref: SymbolRef, days: list[date]) -> dict[date, list[MinuteBar]]:
        """1-minute bars of several days within SPAN_DAYS in one request (ending at the last
        day's close); days IBKR returns nothing for are left out."""
        contract = self._contract(ref)
        end = datetime.combine(days[-1], CLOSE, tzinfo=TORONTO)
        duration = f"{(days[-1] - days[0]).days + 1} D"
        for mdt in (DELAYED, LIVE):
            ib.reqMarketDataType(mdt)
            started = time.monotonic()
            raw = await ib.reqHistoricalDataAsync(
                contract, endDateTime=end, durationStr=duration, barSizeSetting="1 min",
                whatToShow="TRADES", useRTH=True, formatDate=2, timeout=REQUEST_TIMEOUT,
            )
            _check_stalled(raw, started)
            got = {d: bars for d in days if (bars := parse_bars(raw, d))}
            if got:
                self.last_market_data_type = mdt
                return got
        return {}

    def fetch_minutes_days(self, wants: dict[SymbolRef, list[date]]
                           ) -> dict[SymbolRef, dict[date, list[MinuteBar]]]:
        """Several stocks' days of 1-minute bars over ONE gateway connection, a week per
        request. A stock whose request fails is left out (another source can try); a failed
        connection raises SourceUnavailable."""
        if not wants:
            return {}

        async def work(ib) -> dict[SymbolRef, dict[date, list[MinuteBar]]]:
            out: dict[SymbolRef, dict[date, list[MinuteBar]]] = {}
            for ref, days in wants.items():
                out[ref] = {}
                for chunk in day_chunks(days, SPAN_DAYS):
                    try:
                        out[ref].update(await self._span(ib, ref, chunk))
                    except RequestStalled:
                        return out  # the rest are left out for another source
                    except Exception:  # noqa: BLE001, S112 -- this stock's request failed; others go on
                        continue
            return out

        return self._run(work)

    def scan(self, market: Literal["US", "CA"], limit: int,
             side: Literal["UP", "DOWN"] = "UP") -> list[ScanHit]:
        location = _LOCATIONS.get(market)
        if location is None:
            raise SourceUnavailable(f"ibkr: no scanner for market {market!r}")
        from ib_async import ScannerSubscription

        async def work(ib) -> list[ScanHit]:
            ib.reqMarketDataType(DELAYED)
            scans = []
            for code, reason in _SCAN_CODES[side]:
                sub = ScannerSubscription(
                    instrument="STK", locationCode=location, scanCode=code,
                    abovePrice=5, aboveVolume=200000,
                )
                try:
                    raw = await asyncio.wait_for(ib.reqScannerDataAsync(sub), REQUEST_TIMEOUT)
                except TimeoutError as e:  # asyncio's has no message; logs should say what
                    raise TimeoutError("timed out") from e
                scans.append(scan_hits(raw, reason))
            return merge_scans(scans, limit)

        return self._run(work)
