"""Cached price/FX access: source fallback, incremental windows, adjustment refetch."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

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
SPLIT_MIN_CHANGE = 0.05  # raw close moved > 5% on an overlapping date: a split, not a dividend
SPLIT_MAX_DENOMINATOR = 10
SPLIT_RATIO_TOLERANCE = 0.01  # the clean p/q must be within 1% of the observed ratio


@dataclass
class FetchResult:
    source: str | None
    new_bars: int
    missing: bool
    # Set only when an adjustment refetch rewrote history and raw closes moved > 5%:
    # split_ratio is new shares per old share (old close / new close) when it is a clean
    # p/q with q <= 10; otherwise history_changed flags it for a human to check.
    split_ratio: Fraction | None = None
    history_changed: bool = False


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


def split_from_closes(old_close: float, new_close: float) -> tuple[Fraction | None, bool]:
    """(split_ratio, history_changed) from one date's stored vs refetched raw close."""
    if old_close <= 0 or new_close <= 0:
        return None, True
    r = old_close / new_close
    if abs(r - 1) <= SPLIT_MIN_CHANGE:
        return None, False  # dividend-only adjustments leave raw closes alone
    clean = Fraction(r).limit_denominator(SPLIT_MAX_DENOMINATOR)
    if clean > 0 and abs(float(clean) - r) <= SPLIT_RATIO_TOLERANCE * r:
        return clean, False
    return None, True


def _split_check(raw: dict[date, float], full: list[DataBar]) -> tuple[Fraction | None, bool]:
    """Compare raw closes on the most recent date both histories have."""
    new = {b.date: b.close for b in full}
    common = set(raw) & set(new)
    if not common:
        return None, False
    d = max(common)
    return split_from_closes(raw[d], new[d])


def _fill_tail(s: Session, symbol: Symbol, ref: SymbolRef, through: date,
               sources: list[BarSource]) -> tuple[int, list[str]]:
    """Seek bars after the newest stored one, through `through`, from later sources.

    Only appends: a bar is stored only if it is newer than everything already stored, so a
    different source never overwrites overlapping history (adjustment integrity). Stops
    once `through` is stored. Returns (bars added, names of sources that added any).
    """
    added, names = 0, []
    for src in sources:
        last = s.execute(select(func.max(Bar.date)).where(Bar.symbol_id == symbol.id)).scalar()
        if last is None or last >= through:
            break
        try:
            bars = [b for b in src.fetch_bars(ref, last + timedelta(days=1), through)
                    if _finite(b) and last < b.date <= through]
        except SourceUnavailable:
            continue
        for b in bars:
            s.add(_to_row(symbol.id, b, src.name))
        if bars:
            added += len(bars)
            names.append(src.name)
            s.flush()
    return added, names


def ensure_bars(s: Session, symbol: Symbol, through: date, sources: list[BarSource]) -> FetchResult:
    rows = s.execute(
        select(Bar.date, Bar.adj_close, Bar.close).where(Bar.symbol_id == symbol.id)
    ).all()
    stored = {d: a for d, a, _ in rows}
    raw_close = {d: c for d, _, c in rows}
    full_start = through - timedelta(days=HISTORY_DAYS)
    start = (max(stored) - timedelta(days=OVERLAP_DAYS)) if stored else full_start
    ref = _ref(symbol)
    used: str | None = None
    new_bars = 0
    split_ratio: Fraction | None = None
    history_changed = False

    rest: list[BarSource] = []
    for i, src in enumerate(sources):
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
            split_ratio, history_changed = _split_check(raw_close, full)
            s.execute(delete(Bar).where(Bar.symbol_id == symbol.id))
            bars = full
        used = src.name
        for b in bars:
            if b.date not in stored:
                new_bars += 1
            s.merge(_to_row(symbol.id, b, src.name))
        rest = sources[i + 1:]
        break

    s.flush()
    expected = exchange_open(symbol.currency, through)
    if used is not None and expected and s.get(Bar, (symbol.id, through)) is None:
        added, tail_used = _fill_tail(s, symbol, ref, through, rest)
        new_bars += added
        if tail_used:
            used = "+".join([used, *tail_used])
    has_through = s.get(Bar, (symbol.id, through)) is not None
    missing = not has_through and expected
    return FetchResult(source=used, new_bars=new_bars, missing=missing,
                       split_ratio=split_ratio, history_changed=history_changed)


def store_history(s: Session, symbol: Symbol, bars: list[DataBar], source: str) -> int:
    """Store a full fetched history for a symbol with no stored bar (the "no stored history"
    branch of `ensure_bars`); non-finite bars are skipped. Returns the rows stored."""
    if s.execute(select(Bar.date).where(Bar.symbol_id == symbol.id).limit(1)).first():
        raise ValueError("symbol already has bars")
    rows = [_to_row(symbol.id, b, source) for b in bars if _finite(b)]
    s.add_all(rows)
    s.flush()
    return len(rows)


def append_bars(s: Session, symbol: Symbol, bars: list[DataBar], source: str,
                through: date) -> int | None:
    """Append the fetched `bars` dated after the symbol's newest stored bar, through `through`
    (the incremental branch of `ensure_bars`, for bars fetched beforehand). None, storing
    nothing, when an overlapping adjusted close disagrees with stored history: a split or
    dividend adjustment that `ensure_bars` must handle. Returns the rows stored. Flushes."""
    bars = [b for b in bars if _finite(b)]
    if not bars:
        return 0
    first = min(b.date for b in bars)
    stored = dict(s.execute(select(Bar.date, Bar.adj_close).where(
        Bar.symbol_id == symbol.id, Bar.date >= first)).all())
    if _adjusted(stored, bars):
        return None
    last = s.execute(select(func.max(Bar.date)).where(Bar.symbol_id == symbol.id)).scalar()
    rows = [_to_row(symbol.id, b, source) for b in bars
            if (last is None or b.date > last) and b.date <= through]
    s.add_all(rows)
    s.flush()
    return len(rows)


def fetch_history_many(sources: list[BarSource], refs: list[SymbolRef], start: date, end: date
                       ) -> dict[SymbolRef, tuple[list[DataBar], str]]:
    """Daily bars per stock with the source's name, from the first source that has it: a
    source with `fetch_bars_many` serves the batch at once, others stock by stock."""
    out: dict[SymbolRef, tuple[list[DataBar], str]] = {}
    for src in sources:
        todo = [r for r in refs if r not in out]
        if not todo:
            break
        many = getattr(src, "fetch_bars_many", None)
        if many is not None:
            try:
                out.update({r: (bars, src.name) for r, bars in many(todo, start, end).items()
                            if bars})
            except SourceUnavailable:
                pass
            continue
        for ref in todo:
            try:
                bars = src.fetch_bars(ref, start, end)
            except SourceUnavailable:
                continue
            if bars:
                out[ref] = (bars, src.name)
    return out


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
