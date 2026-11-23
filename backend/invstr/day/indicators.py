"""Intraday indicators. `df` is one session's bars (naive-UTC ts index, open/high/low/close/volume);
`history` is the previous sessions' bars at the same bar size. Times are Toronto-local (open 09:30)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from invstr.calendar import TORONTO

OPEN_MINUTES = 9 * 60 + 30


def minutes_since_open(df: pd.DataFrame) -> pd.Series:
    """Minutes from 09:30 Toronto to each bar's start."""
    if df.empty:
        return pd.Series(dtype=float, index=df.index)
    local = df.index.tz_localize("UTC").tz_convert(TORONTO)
    return pd.Series((local.hour * 60 + local.minute - OPEN_MINUTES).astype(float), index=df.index)


def vwap(df: pd.DataFrame) -> pd.Series:
    """Cumulative volume-weighted average of the typical price (high+low+close)/3."""
    typical = (df["high"] + df["low"] + df["close"]) / 3
    volume = df["volume"].astype(float)
    return (typical * volume).cumsum() / volume.cumsum().where(volume.cumsum() > 0)


def _opening_range(df: pd.DataFrame, minutes: int, column: str, agg: str) -> pd.Series:
    since = minutes_since_open(df)
    in_range = (since >= 0) & (since < minutes)
    if df.empty or not in_range.any():
        return pd.Series(np.nan, index=df.index)
    value = getattr(df.loc[in_range, column], agg)()
    return pd.Series(np.where(since < minutes, np.nan, value), index=df.index)


def opening_range_high(df: pd.DataFrame, minutes: int) -> pd.Series:
    """High of the bars starting before 09:30 + minutes; NaN until the range is complete."""
    return _opening_range(df, minutes, "high", "max")


def opening_range_low(df: pd.DataFrame, minutes: int) -> pd.Series:
    return _opening_range(df, minutes, "low", "min")


def relative_volume(df: pd.DataFrame, history: pd.DataFrame, days: int) -> pd.Series:
    """Cumulative volume so far / mean cumulative volume at the same minute of the session over
    the last `days` sessions of `history` (sessions missing that minute are ignored)."""
    out = pd.Series(np.nan, index=df.index)
    if df.empty or history is None or history.empty:
        return out
    local_dates = history.index.tz_localize("UTC").tz_convert(TORONTO).date
    dates = sorted(set(local_dates))[-days:]
    offsets = minutes_since_open(history)
    cols = []
    for d in dates:
        part = history[local_dates == d]
        cum = part["volume"].astype(float).cumsum()
        cum.index = offsets[local_dates == d].to_numpy()
        cols.append(cum[~cum.index.duplicated(keep="last")])
    if not cols:
        return out
    avg = pd.concat(cols, axis=1).mean(axis=1)
    cum_today = df["volume"].astype(float).cumsum()
    avg_at = pd.Series(avg.reindex(minutes_since_open(df).to_numpy()).to_numpy(), index=df.index)
    return (cum_today / avg_at.where(avg_at > 0))


def gap_pct(df: pd.DataFrame, prev_close: float | None) -> pd.Series:
    """% the session's first open is above the previous close (same value on every bar)."""
    if df.empty or not prev_close:
        return pd.Series(np.nan, index=df.index)
    return pd.Series((float(df["open"].iloc[0]) / prev_close - 1) * 100, index=df.index)


def day_high(df: pd.DataFrame) -> pd.Series:
    return df["high"].cummax()


def day_low(df: pd.DataFrame) -> pd.Series:
    return df["low"].cummin()
