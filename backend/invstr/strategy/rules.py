from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field, model_validator

from invstr.indicators import days_since_low, ema, highest_high, lowest_low, rsi, sma, volatility

SEED_RSI_DEF = {
    "buy_all": [{
        "left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
        "op": "below",
        "right": {"kind": "number", "value": 30},
    }],
    "sell_any": [{
        "left": {"kind": "indicator", "indicator": "rsi", "params": {"period": 14}},
        "op": "above",
        "right": {"kind": "number", "value": 70},
    }],
    "stop_pct": 10,
}

PERIOD_INDICATORS = {"rsi", "sma", "ema", "avg_volume", "lowest_low", "highest_high",
                     "days_since_low", "volatility"}

IndicatorName = Literal["rsi", "sma", "ema", "close", "open", "high", "low", "volume", "avg_volume",
                        "lowest_low", "highest_high", "days_since_low", "volatility"]


class Operand(BaseModel):
    kind: Literal["indicator", "number"]
    indicator: IndicatorName | None = None
    params: dict[str, int] = {}
    value: float | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "indicator" and self.indicator is None:
            raise ValueError("indicator operand requires 'indicator'")
        if self.kind == "number" and self.value is None:
            raise ValueError("number operand requires 'value'")
        if self.kind == "indicator":
            if self.indicator in PERIOD_INDICATORS:
                period = self.params.get("period")
                if set(self.params) != {"period"} or not 2 <= period <= 200:
                    raise ValueError(f"{self.indicator} requires params {{'period': n}} with 2 <= n <= 200")
            elif self.params:
                raise ValueError(f"{self.indicator} takes no params")
        return self


class Condition(BaseModel):
    left: Operand
    op: Literal["above", "below", "crosses_above", "crosses_below"]
    right: Operand


class StrategyDef(BaseModel):
    buy_all: list[Condition] = Field(min_length=1, max_length=5)
    sell_any: list[Condition] = Field(min_length=1, max_length=5)
    stop_pct: float = Field(10.0, gt=0, lt=100)
    # SHORT: buy_all opens a short (SHORT signals), sell_any covers it (COVER signals)
    direction: Literal["LONG", "SHORT"] = "LONG"


def operand_series(op: Operand, df: pd.DataFrame) -> pd.Series:
    if op.kind == "number":
        return pd.Series(float(op.value), index=df.index)
    name = op.indicator
    adj = df["adj_close"]
    if name == "close":
        return adj.astype(float)
    if name in ("open", "high", "low"):
        return df[name] * (adj / df["close"])
    if name == "volume":
        return df["volume"].astype(float)
    if name == "avg_volume":
        return sma(df["volume"].astype(float), op.params.get("period", 20))
    if name in ("lowest_low", "highest_high", "days_since_low"):
        n = op.params.get("period", 20)
        side = df["high" if name == "highest_high" else "low"] * (adj / df["close"])
        if name == "lowest_low":
            return lowest_low(side, n)
        if name == "highest_high":
            return highest_high(side, n)
        return days_since_low(side, n)
    if name == "volatility":
        return volatility(adj, op.params.get("period", 20))
    if name == "rsi":
        return rsi(adj, op.params.get("period", 14))
    if name == "sma":
        return sma(adj, op.params.get("period", 20))
    return ema(adj, op.params.get("period", 20))


def condition_mask(c: Condition, df: pd.DataFrame) -> pd.Series:
    left = operand_series(c.left, df)
    right = operand_series(c.right, df)
    if c.op == "above":
        m = left > right
    elif c.op == "below":
        m = left < right
    elif c.op == "crosses_above":
        m = (left > right) & (left.shift(1) <= right.shift(1))
    else:
        m = (left < right) & (left.shift(1) >= right.shift(1))
    return m.fillna(False).astype(bool)


def buy_mask(d: StrategyDef, df: pd.DataFrame) -> pd.Series:
    m = pd.Series(True, index=df.index)
    for c in d.buy_all:
        m &= condition_mask(c, df)
    return m


def sell_mask(d: StrategyDef, df: pd.DataFrame) -> pd.Series:
    m = pd.Series(False, index=df.index)
    for c in d.sell_any:
        m |= condition_mask(c, df)
    return m


def strength(d: StrategyDef, df: pd.DataFrame) -> pd.Series:
    c = d.buy_all[0]
    left = operand_series(c.left, df)
    right = operand_series(c.right, df)
    below = c.op in ("below", "crosses_below")
    diff = (right - left) if below else (left - right)
    denom = right.abs()
    return (diff / denom.where(denom != 0)).where(denom != 0, (left - right).abs())
