"""Cached price/FX access: source fallback, incremental windows, adjustment refetch."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from invstr.calendar import exchange_open
from invstr.data.types import Bar as DataBar
from invstr.data.types import BarSource, SourceUnavailable, SymbolRef
from invstr.models import Bar, FxRate, Symbol

HISTORY_DAYS = 3650  # ~10 years
OVERLAP_DAYS = 5
ADJ_TOLERANCE = 1e-4  # 0.01%


@dataclass
class FetchResult:
    source: str | None
    new_bars: int
    missing: bool


@dataclass
class FxResult:
    rate: Decimal
    rate_date: date
    stale: bool
    source: str | None


def _finite(b: DataBar) -> bool:
    return all(
        math.isfinite(v) for v in (b.open, b.high, b.low, b.close, b.adj_close)
    )


def _ref(symbol: Symbol) -> SymbolRef:
    return SymbolRef(symbol.ticker, symbol.currency, symbol.exchange, symbol.con_id)


def _to_row(symbol_id: int, b: DataBar, source: str) -> Bar:
    return Bar(
        symbol_id=symbol_id, date=b.date, open=b.open, high=b.high, low=b.low,
        close=b.close, adj_close=b.adj_close, volume=b.volume, source=source,
    )


def _adjusted(stored: dict[date, float], bars: list[DataBar]) -> bool:
    for b in bars:
        old = stored.get(b.date)
        if old is not None and abs(b.adj_close - old) > ADJ_TOLERANCE * abs(old):
            return True
    return False


def ensure_bars(s: Session, symbol: Symbol, through: date, sources: list[BarSource]) -> FetchResult:
    stored = {
        d: a
        for d, a in s.execute(
            select(Bar.date, Bar.adj_close).where(Bar.symbol_id == symbol.id)
        ).all()
    }
    full_start = through - timedelta(days=HISTORY_DAYS)
    start = (max(stored) - timedelta(days=OVERLAP_DAYS)) if stored else full_start
    ref = _ref(symbol)
    used: str | None = None
    new_bars = 0

    for src in sources:
        try:
            bars = [b for b in src.fetch_bars(ref, start, through) if _finite(b)]
        except SourceUnavailable:
            continue
        if not bars:
            continue
        if stored and _adjusted(stored, bars):
            # Split/dividend adjustment: stored history is stale, replace it all.
            # If the full refetch fails, leave the cache untouched (so the next run
            # re-detects the mismatch) and try the next source.
            try:
                full = [b for b in src.fetch_bars(ref, full_start, through) if _finite(b)]
            except SourceUnavailable:
                continue
            if not full:
                continue
            s.execute(delete(Bar).where(Bar.symbol_id == symbol.id))
            bars = full
        used = src.name
        for b in bars:
            if b.date not in stored:
                new_bars += 1
            s.merge(_to_row(symbol.id, b, src.name))
        break

    s.flush()
    has_through = s.get(Bar, (symbol.id, through)) is not None
    missing = not has_through and exchange_open(symbol.currency, through)
    return FetchResult(source=used, new_bars=new_bars, missing=missing)


def ensure_fx(s: Session, through: date, sources: list[BarSource]) -> FxResult:
    last = s.execute(select(func.max(FxRate.date))).scalar()
    if last is None or last < through:
        start = (last - timedelta(days=OVERLAP_DAYS)) if last else through - timedelta(
            days=HISTORY_DAYS
        )
        for src in sources:
            try:
                rates = src.fetch_usd_cad(start, through)
            except SourceUnavailable:
                continue
            rates = {d: r for d, r in rates.items() if r and r > 0}
            if not rates:
                continue
            for d, r in rates.items():
                s.merge(FxRate(date=d, usd_cad=r, source=src.name))
            s.flush()
            break
    row = s.execute(
        select(FxRate).where(FxRate.date <= through).order_by(FxRate.date.desc()).limit(1)
    ).scalar_one_or_none()
    if row is None:
        raise RuntimeError("no USD/CAD rate available")
    return FxResult(row.usd_cad, row.date, row.date < through, row.source)


def _bar(r: Bar) -> DataBar:
    return DataBar(r.date, r.open, r.high, r.low, r.close, r.adj_close, r.volume)


def get_frame(s: Session, symbol_id: int, end: date, lookback: int = 400) -> pd.DataFrame:
    rows = (
        s.execute(
            select(Bar)
            .where(Bar.symbol_id == symbol_id, Bar.date <= end)
            .order_by(Bar.date.desc())
            .limit(lookback)
        )
        .scalars()
        .all()
    )
    cols = ["open", "high", "low", "close", "adj_close", "volume"]
    df = pd.DataFrame(
        [[r.open, r.high, r.low, r.close, r.adj_close, r.volume] for r in reversed(rows)],
        columns=cols,
        index=pd.Index([r.date for r in reversed(rows)], name="date"),
    )
    df = df.replace([np.inf, -np.inf], np.nan).dropna()  # NaN would poison rolling indicators
    return df


def bar_on(s: Session, symbol_id: int, d: date) -> DataBar | None:
    r = s.get(Bar, (symbol_id, d))
    return _bar(r) if r else None


def last_close_on_or_before(s: Session, symbol_id: int, d: date) -> DataBar | None:
    r = s.execute(
        select(Bar).where(Bar.symbol_id == symbol_id, Bar.date <= d).order_by(Bar.date.desc()).limit(1)
    ).scalar_one_or_none()
    return _bar(r) if r else None
