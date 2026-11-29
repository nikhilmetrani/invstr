"""Day-trading strategy rules: conditions on intraday bars (see spec 3.4)."""

from __future__ import annotations

import re
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from invstr.day import indicators as ix
from invstr.indicators import ema, highest_high, lowest_low, rsi, sma

IndicatorName = Literal["close", "open", "high", "low", "volume", "vwap", "or_high", "or_low",
                        "rel_volume", "gap_pct", "day_high", "day_low", "minutes_since_open",
                        "rsi", "sma", "ema", "avg_volume", "lowest_low", "highest_high"]
PERIOD_INDICATORS = {"rsi", "sma", "ema", "avg_volume", "lowest_low", "highest_high"}
# parameter name -> (min, max) per indicator that takes one
PARAMS = {**{n: ("period", 2, 200) for n in PERIOD_INDICATORS},
          "or_high": ("minutes", 1, 60), "or_low": ("minutes", 1, 60),
          "rel_volume": ("days", 2, 30)}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class DayOperand(BaseModel):
    kind: Literal["indicator", "number"]
    indicator: IndicatorName | None = None
    params: dict[str, int] = {}
    value: float | None = None
    scale: float = Field(1.0, gt=0, le=10)
    bars_ago: int = Field(0, ge=0, le=60)

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "number":
            if self.value is None:
                raise ValueError("number operand requires 'value'")
            return self
        if self.indicator is None:
            raise ValueError("indicator operand requires 'indicator'")
        spec = PARAMS.get(self.indicator)
        if spec is None:
            if self.params:
                raise ValueError(f"{self.indicator} takes no params")
        else:
            name, lo, hi = spec
            v = self.params.get(name)
            if set(self.params) != {name} or not lo <= v <= hi:
                raise ValueError(f"{self.indicator} requires params {{'{name}': n}} with {lo} <= n <= {hi}")
        return self


class DayCondition(BaseModel):
    left: DayOperand
    op: Literal["above", "below", "crosses_above", "crosses_below", "rising", "falling"]
    right: DayOperand | None = None
    bars: int = Field(3, ge=2, le=20)

    @model_validator(mode="after")
    def _check(self):
        if self.op in ("rising", "falling"):
            if self.right is not None:
                raise ValueError(f"{self.op} takes no right operand")
        elif self.right is None:
            raise ValueError(f"{self.op} requires a right operand")
        return self


class StopSpec(BaseModel):
    kind: Literal["PCT", "LEVEL", "PRICE"]
    pct: float | None = Field(None, gt=0, le=50)
    level: Literal["or_low", "or_high", "vwap", "day_low", "day_high"] | None = None
    price: float | None = Field(None, gt=0)
    buffer_pct: float = Field(0.0, ge=0, le=5)

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "PCT" and self.pct is None:
            raise ValueError("a PCT stop requires 'pct'")
        if self.kind == "LEVEL" and self.level is None:
            raise ValueError("a LEVEL stop requires 'level'")
        if self.kind == "PRICE" and self.price is None:
            raise ValueError("a PRICE stop requires 'price'")
        return self


class TargetSpec(BaseModel):
    kind: Literal["PCT", "R", "LEVEL", "PRICE", "NONE"] = "NONE"
    pct: float | None = Field(None, gt=0, le=100)
    r: float | None = Field(None, ge=0.5, le=10)
    level: Literal["vwap", "day_high", "or_high", "day_low", "or_low"] | None = None
    price: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _check(self):
        need = {"PCT": "pct", "R": "r", "LEVEL": "level", "PRICE": "price"}.get(self.kind)
        if need and getattr(self, need) is None:
            raise ValueError(f"a {self.kind} target requires '{need}'")
        return self


# The levels a stop and a target may use, by direction: a long's stop sits below the entry and
# its target above; a short's the other way round.
STOP_LEVELS = {"LONG": ("or_low", "vwap", "day_low"), "SHORT": ("or_high", "vwap", "day_high")}
TARGET_LEVELS = {"LONG": ("vwap", "day_high", "or_high"), "SHORT": ("vwap", "day_low", "or_low")}


def _names(levels: tuple[str, ...]) -> str:
    return f"{', '.join(levels[:-1])} or {levels[-1]}"


class DayStrategyDef(BaseModel):
    # Which stocks it watches is the account's choice (watchlists and morning scan picks);
    # `markets` filters which of them it trades. Old `use_scan` / `top_n` keys are ignored.
    markets: list[Literal["US", "CA"]] = Field(min_length=1, max_length=2)
    bar_minutes: Literal[1, 5] = 1
    entry_from: str = "09:35"
    entry_until: str = "15:30"
    buy_all: list[DayCondition] = Field(min_length=1, max_length=5)
    sell_any: list[DayCondition] = Field(default=[], max_length=5)
    stop: StopSpec
    target: TargetSpec = TargetSpec()
    direction: Literal["LONG", "SHORT"] = "LONG"

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.markets)) != len(self.markets):
            raise ValueError("markets must not repeat")
        for t in (self.entry_from, self.entry_until):
            if not _HHMM.match(t):
                raise ValueError("times must be HH:MM")
        if self.entry_from < "09:30":
            raise ValueError("entry_from must be 09:30 or later")
        if self.entry_until > "15:59":
            raise ValueError("entry_until must be 15:59 or earlier")
        if self.entry_until <= self.entry_from:
            raise ValueError("entry_until must be after entry_from")
        short = self.direction == "SHORT"
        if self.stop.kind == "LEVEL" and self.stop.level not in STOP_LEVELS[self.direction]:
            where = "above" if short else "below"
            raise ValueError(f"a {'short' if short else 'long'}'s stop must be {where} the entry "
                             f"({_names(STOP_LEVELS[self.direction])})")
        if self.target.kind == "LEVEL" and self.target.level not in TARGET_LEVELS[self.direction]:
            where = "below" if short else "above"
            raise ValueError(f"a {'short' if short else 'long'}'s target must be {where} the "
                             f"entry ({_names(TARGET_LEVELS[self.direction])})")
        return self


def operand_series(op: DayOperand, df: pd.DataFrame, history: pd.DataFrame | None = None,
                   prev_close: float | None = None) -> pd.Series:
    if op.kind == "number":
        s = pd.Series(float(op.value), index=df.index)
    else:
        s = _indicator_series(op, df, history, prev_close)
    if op.bars_ago:
        s = s.shift(op.bars_ago)
    return s * op.scale


def _indicator_series(op: DayOperand, df, history, prev_close) -> pd.Series:
    name = op.indicator
    p = next(iter(op.params.values()), None)
    close = df["close"].astype(float)
    if name in ("close", "open", "high", "low"):
        return df[name].astype(float)
    if name == "volume":
        return df["volume"].astype(float)
    if name == "vwap":
        return ix.vwap(df)
    if name == "or_high":
        return ix.opening_range_high(df, p)
    if name == "or_low":
        return ix.opening_range_low(df, p)
    if name == "rel_volume":
        return ix.relative_volume(df, history, p)
    if name == "gap_pct":
        return ix.gap_pct(df, prev_close)
    if name == "day_high":
        return ix.day_high(df)
    if name == "day_low":
        return ix.day_low(df)
    if name == "minutes_since_open":
        return ix.minutes_since_open(df)
    if name == "avg_volume":
        return sma(df["volume"].astype(float), p)
    if name == "lowest_low":
        return lowest_low(df["low"].astype(float), p)
    if name == "highest_high":
        return highest_high(df["high"].astype(float), p)
    if name == "rsi":
        return rsi(close, p)
    if name == "sma":
        return sma(close, p)
    return ema(close, p)


def condition_mask(c: DayCondition, df, history=None, prev_close=None) -> pd.Series:
    left = operand_series(c.left, df, history, prev_close)
    if c.op in ("rising", "falling"):
        step = left.diff() > 0 if c.op == "rising" else left.diff() < 0
        m = step.rolling(c.bars - 1).min() == 1
        return m.fillna(False).astype(bool)
    right = operand_series(c.right, df, history, prev_close)
    # Where the right side has no previous value (the opening range is not complete until its
    # first bar after the range) the current value stands in, so a cross can fire on that first
    # bar. A missing previous left value never fires: there is nothing to cross from.
    prev_right = right.shift(1).fillna(right)
    if c.op == "above":
        m = left > right
    elif c.op == "below":
        m = left < right
    elif c.op == "crosses_above":
        m = (left > right) & (left.shift(1) <= prev_right)
    else:
        m = (left < right) & (left.shift(1) >= prev_right)
    return m.fillna(False).astype(bool)


def buy_signal(d: DayStrategyDef, df, history=None, prev_close=None) -> bool:
    if df.empty:
        return False
    return all(bool(condition_mask(c, df, history, prev_close).iloc[-1]) for c in d.buy_all)


def sell_signal(d: DayStrategyDef, df, history=None, prev_close=None) -> bool:
    if df.empty:
        return False
    return any(bool(condition_mask(c, df, history, prev_close).iloc[-1]) for c in d.sell_any)


def strength(d: DayStrategyDef, df, history=None, prev_close=None) -> float:
    """Relative distance of the first buy condition on the last bar (0 when not computable)."""
    c = d.buy_all[0]
    if df.empty or c.right is None:
        return 0.0
    left = float(operand_series(c.left, df, history, prev_close).iloc[-1])
    right = float(operand_series(c.right, df, history, prev_close).iloc[-1])
    if np.isnan(left) or np.isnan(right):
        return 0.0
    diff = (right - left) if c.op in ("below", "crosses_below") else (left - right)
    return diff / abs(right) if right != 0 else abs(left - right)


def level_value(level: str, df: pd.DataFrame, or_minutes: int = 5) -> float:
    """Latest value of a stop/target level (NaN when not available yet)."""
    if df.empty:
        return float("nan")
    s = {"or_low": lambda: ix.opening_range_low(df, or_minutes),
         "or_high": lambda: ix.opening_range_high(df, or_minutes),
         "vwap": lambda: ix.vwap(df),
         "day_low": lambda: ix.day_low(df),
         "day_high": lambda: ix.day_high(df)}[level]()
    return float(s.iloc[-1])
