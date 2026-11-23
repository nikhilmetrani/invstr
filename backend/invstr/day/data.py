"""Intraday types, source fallback and storage. Timestamps are naive UTC, minute start."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.models import IntradayBar

TORONTO = ZoneInfo("America/Toronto")
UTC = ZoneInfo("UTC")
OPEN = time(9, 30)
CLOSE = time(16, 0)
_OPEN_MINUTES = 9 * 60 + 30
COLUMNS = ["open", "high", "low", "close", "volume", "source"]


@dataclass(frozen=True)
class MinuteBar:
    ts: datetime  # naive UTC, minute start
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(frozen=True)
class ScanHit:
    ticker: str
    currency: str
    exchange: str
    gap_pct: float | None
    rel_volume: float | None
    reason: str


class IntradaySource(Protocol):
    name: str

    def fetch_minutes(self, ref: SymbolRef, day: date, bar_minutes: int = 1) -> list[MinuteBar]:
        """Regular-hours bars for `day`."""
        ...

    def scan(self, market: Literal["US", "CA"], limit: int) -> list[ScanHit]:
        """Raises SourceUnavailable when the market is unsupported."""
        ...

    def max_history_days(self, bar_minutes: int) -> int: ...


def in_regular_hours(ts: datetime) -> bool:
    """True when a naive-UTC bar start falls in 09:30-16:00 Toronto."""
    t = ts.replace(tzinfo=UTC).astimezone(TORONTO).time()
    return OPEN <= t < CLOSE


def local_date(ts: datetime) -> date:
    return ts.replace(tzinfo=UTC).astimezone(TORONTO).date()


def fetch_with_fallback(
    sources: list[IntradaySource], ref: SymbolRef, day: date, bar_minutes: int = 1
) -> tuple[list[MinuteBar], str]:
    """Bars from the first source that returns any, with that source's name."""
    errors: list[str] = []
    for src in sources:
        try:
            bars = src.fetch_minutes(ref, day, bar_minutes)
        except SourceUnavailable as e:
            errors.append(str(e))
            continue
        if bars:
            return bars, src.name
        errors.append(f"{src.name}: no bars")
    raise SourceUnavailable("; ".join(errors) or "no intraday sources")


def store_minutes(s: Session, symbol_id: int, bars: list[MinuteBar], source: str) -> None:
    """Upsert by (symbol_id, ts); of duplicate minutes in `bars` the last wins. A yahoo bar
    never overwrites an ibkr one. Caller commits."""
    if not bars:
        return
    bars = list({b.ts: b for b in bars}.values())
    lo, hi = min(b.ts for b in bars), max(b.ts for b in bars)
    existing = {
        r.ts: r
        for r in s.execute(
            select(IntradayBar).where(
                IntradayBar.symbol_id == symbol_id, IntradayBar.ts >= lo, IntradayBar.ts <= hi
            )
        ).scalars()
    }
    for b in bars:
        row = existing.get(b.ts)
        if row is None:
            s.add(IntradayBar(symbol_id=symbol_id, ts=b.ts, open=b.open, high=b.high, low=b.low,
                              close=b.close, volume=b.volume, source=source))
            continue
        if row.source == "ibkr" and source != "ibkr":
            continue
        row.open, row.high, row.low, row.close = b.open, b.high, b.low, b.close
        row.volume, row.source = b.volume, source
    s.flush()


def load_minutes(s: Session, symbol_id: int, start_ts: datetime, end_ts: datetime) -> pd.DataFrame:
    """Bars with start_ts <= ts < end_ts (naive UTC), indexed by ts."""
    rows = s.execute(
        select(IntradayBar)
        .where(IntradayBar.symbol_id == symbol_id, IntradayBar.ts >= start_ts, IntradayBar.ts < end_ts)
        .order_by(IntradayBar.ts)
    ).scalars().all()
    df = pd.DataFrame(
        [(r.open, r.high, r.low, r.close, r.volume, r.source) for r in rows],
        columns=COLUMNS,
        index=pd.DatetimeIndex([r.ts for r in rows], name="ts"),
    )
    return df


def _combined_source(sources: pd.Series) -> str:
    return "ibkr" if (sources == "ibkr").all() else "yahoo"


def resample(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Aggregate 1-minute bars into `minutes`-minute bars aligned to 09:30 Toronto."""
    if df.empty:
        return df.copy()
    local = df.index.tz_localize("UTC").tz_convert(TORONTO)
    since_open = local.hour * 60 + local.minute - _OPEN_MINUTES
    bucket = df.index - pd.to_timedelta(since_open % minutes, unit="min")
    grouped = df.groupby(bucket)
    out = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
            "volume": grouped["volume"].sum(),
            "source": grouped["source"].agg(_combined_source),
        }
    )
    out.index.name = "ts"
    return out


def _sources_for(config, ibkr_offset: int) -> list[IntradaySource]:
    from invstr.day.ibkr_intraday import IbkrIntraday
    from invstr.day.yahoo_intraday import YahooIntraday

    out: list[IntradaySource] = []
    if "ibkr" in config.data_sources:
        out.append(IbkrIntraday(config.ib_host, config.ib_port, config.ib_client_id + ibkr_offset))
    out.append(YahooIntraday())
    return out


def intraday_sources(config) -> list[IntradaySource]:
    """Live feed and morning scan: IBKR (client id +4) when configured, Yahoo as the stand-in."""
    return _sources_for(config, 4)


def replay_sources(config) -> list[IntradaySource]:
    """Replay history: its own IBKR client id (+5) so it never collides with the live feed."""
    return _sources_for(config, 5)
