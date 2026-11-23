"""Trading calendar and fill-date rules. Pure module, no DB access."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

TORONTO = ZoneInfo("America/Toronto")
MARKET_OPEN = time(9, 30)
RUN_TIME = time(17, 0)
_EXCHANGES = {"USD": "NYSE", "CAD": "TSX"}
_MAX_SEARCH_DAYS = 15


@cache
def _calendar(exchange: str):
    return mcal.get_calendar(exchange)


@cache
def _sessions(exchange: str, year: int) -> frozenset[date]:
    sched = _calendar(exchange).schedule(date(year, 1, 1), date(year, 12, 31))
    return frozenset(ts.date() for ts in sched.index)


def _exchange_for(currency: str) -> str:
    try:
        return _EXCHANGES[currency]
    except KeyError:
        raise ValueError(f"unknown currency: {currency!r}") from None


def _local(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(TORONTO)


def exchange_open(currency: str, d: date) -> bool:
    return d in _sessions(_exchange_for(currency), d.year)


def is_run_day(d: date) -> bool:
    return any(exchange_open(c, d) for c in _EXCHANGES)


def run_days(start: date, end: date) -> list[date]:
    out: list[date] = []
    d = start
    while d <= end:
        if is_run_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def next_fill_date(now: datetime, currency: str) -> date:
    _exchange_for(currency)
    local = _local(now)
    d = local.date()
    if exchange_open(currency, d) and local.time() < MARKET_OPEN:
        return d
    for _ in range(_MAX_SEARCH_DAYS):
        d += timedelta(days=1)
        if exchange_open(currency, d):
            return d
    raise RuntimeError("no trading day found")  # pragma: no cover


def latest_completed_session(now: datetime) -> date | None:
    local = _local(now)
    d = local.date()
    if not (is_run_day(d) and local.time() >= RUN_TIME):
        d -= timedelta(days=1)
        for _ in range(_MAX_SEARCH_DAYS):
            if is_run_day(d):
                break
            d -= timedelta(days=1)
        else:
            return None
    return d


@cache
def _session_bounds(exchange: str, d: date) -> tuple[datetime, datetime] | None:
    sched = _calendar(exchange).schedule(d, d)
    if sched.empty:
        return None
    row = sched.iloc[0]
    return tuple(row[c].tz_convert("UTC").tz_localize(None).to_pydatetime()
                 for c in ("market_open", "market_close"))


def session_open_ts(currency: str, day: date) -> datetime | None:
    """The market's open on `day` as naive UTC; None when it has no session that day."""
    b = _session_bounds(_exchange_for(currency), day)
    return None if b is None else b[0]


def session_close_ts(currency: str, day: date) -> datetime | None:
    """The market's close on `day` as naive UTC (early on half days); None on a holiday."""
    b = _session_bounds(_exchange_for(currency), day)
    return None if b is None else b[1]


def next_session_day(currency: str, day: date) -> date:
    """The first session day of the market after `day`."""
    d = day
    for _ in range(_MAX_SEARCH_DAYS):
        d += timedelta(days=1)
        if exchange_open(currency, d):
            return d
    raise RuntimeError("no trading day found")  # pragma: no cover
