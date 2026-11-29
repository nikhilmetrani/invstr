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
    name: str = ""  # the company name when the source gives one


class IntradaySource(Protocol):
    name: str

    def fetch_minutes(self, ref: SymbolRef, day: date, bar_minutes: int = 1) -> list[MinuteBar]:
        """Regular-hours bars for `day`."""
        ...

    def scan(self, market: Literal["US", "CA"], limit: int,
             side: Literal["UP", "DOWN"] = "UP") -> list[ScanHit]:
        """Gainers (UP) or losers (DOWN). Raises SourceUnavailable when the market is unsupported."""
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


DayBars = dict[date, tuple[list[MinuteBar], str]]


def day_chunks(days: list[date], span: int) -> list[list[date]]:
    """`days` sorted and grouped so each group covers at most `span` calendar days (one
    request each)."""
    chunks: list[list[date]] = []
    for d in sorted(set(days)):
        if chunks and (d - chunks[-1][0]).days < span:
            chunks[-1].append(d)
        else:
            chunks.append([d])
    return chunks


def _days_from(src, todo: dict[SymbolRef, list[date]]) -> dict[SymbolRef, dict[date, list[MinuteBar]]]:
    many = getattr(src, "fetch_minutes_days", None)
    if many is not None:
        return many(todo)
    out: dict[SymbolRef, dict[date, list[MinuteBar]]] = {}
    for ref, days in todo.items():
        out[ref] = {}
        for d in days:
            try:
                out[ref][d] = src.fetch_minutes(ref, d)
            except SourceUnavailable:
                continue
    return out


def fetch_minute_days(sources: list[IntradaySource], wants: dict[SymbolRef, list[date]]
                      ) -> dict[SymbolRef, DayBars]:
    """Several stocks' days of 1-minute bars, each (stock, day) from the first source that
    has it. A source with `fetch_minutes_days` serves the whole batch at once (one
    connection, several days per request); others are asked day by day. Days no source
    serves are left out; a source that can't connect is skipped."""
    out: dict[SymbolRef, DayBars] = {ref: {} for ref in wants}
    for src in sources:
        todo = {ref: [d for d in days if d not in out[ref]] for ref, days in wants.items()}
        todo = {ref: days for ref, days in todo.items() if days}
        if not todo:
            break
        try:
            got = _days_from(src, todo)
        except SourceUnavailable:
            continue
        for ref, by_day in got.items():
            for d, bars in by_day.items():
                if bars and d in todo.get(ref, ()):
                    out[ref][d] = (bars, src.name)
    return out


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


def replay_daily_sources(config) -> list:
    """Daily prices for ranking a replay's stocks in play: Yahoo first (one batch download
    for many stocks), then IBKR on the replay's client id (+5) for the stocks Yahoo lacks."""
    from invstr.data.ibkr import IbkrSource
    from invstr.data.yahoo import YahooSource

    out: list = [YahooSource()]
    if "ibkr" in config.data_sources:
        out.append(IbkrSource(config.ib_host, config.ib_port, config.ib_client_id + 5))
    return out
