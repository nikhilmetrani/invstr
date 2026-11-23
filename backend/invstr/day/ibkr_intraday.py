"""IBKR intraday bars and scanner. Read-only connection; never places orders."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Literal

from invstr.data.ibkr import IbkrSource
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import CLOSE, TORONTO, UTC, MinuteBar, ScanHit, in_regular_hours

_BAR_SIZES = {1: "1 min", 5: "5 mins"}
_LOCATIONS = {"US": "STK.US.MAJOR", "CA": "STK.CA"}
_SCAN_CODES = (("TOP_PERC_GAIN", "IBKR top % gainer"), ("HOT_BY_VOLUME", "IBKR most active"))
DELAYED, LIVE = 3, 1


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
        out.append(ScanHit(c.symbol, c.currency, c.primaryExchange or "", None, None, reason))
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
                                          old.rel_volume, f"{old.reason}, {h.reason}")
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
            raw = await ib.reqHistoricalDataAsync(
                contract, endDateTime=end, durationStr="1 D", barSizeSetting=size,
                whatToShow="TRADES", useRTH=True, formatDate=2,
            )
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
                except Exception as e:  # noqa: BLE001 -- API error for this stock, reported in the result
                    out[ref] = SourceUnavailable(f"ibkr: {type(e).__name__}: {e}")
            return out

        return self._run(work)

    def scan(self, market: Literal["US", "CA"], limit: int) -> list[ScanHit]:
        location = _LOCATIONS.get(market)
        if location is None:
            raise SourceUnavailable(f"ibkr: no scanner for market {market!r}")
        from ib_async import ScannerSubscription

        async def work(ib) -> list[ScanHit]:
            ib.reqMarketDataType(DELAYED)
            scans = []
            for code, reason in _SCAN_CODES:
                sub = ScannerSubscription(
                    instrument="STK", locationCode=location, scanCode=code,
                    abovePrice=5, aboveVolume=200000,
                )
                scans.append(scan_hits(await ib.reqScannerDataAsync(sub), reason))
            return merge_scans(scans, limit)

        return self._run(work)
