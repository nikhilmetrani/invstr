import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from invstr.indicators import rsi
from invstr.strategy.rules import (
    SEED_RSI_DEF,
    Condition,
    Operand,
    StrategyDef,
    buy_mask,
    condition_mask,
    operand_series,
    sell_mask,
    strength,
)


def make_df(close, adj=None):
    close = np.asarray(close, dtype=float)
    adj = close if adj is None else np.asarray(adj, dtype=float)
    return pd.DataFrame(
        {"open": close, "high": close, "low": close, "close": close,
         "adj_close": adj, "volume": 1000.0},
        index=pd.date_range("2024-01-01", periods=len(close)),
    )


def num(v):
    return Operand(kind="number", value=v)


def ind(name, **params):
    return Operand(kind="indicator", indicator=name, params=params)


def rsi_df(target_last):
    # 40 flat-ish rising bars, then craft last bar by search over final close
    base = list(100 + np.sin(np.arange(60)) * 3)
    lo, hi = 0.0, 300.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if rsi(pd.Series(base + [mid])).iloc[-1] < target_last:
            lo = mid
        else:
            hi = mid
    return make_df(base + [(lo + hi) / 2])


def test_seeded_rsi_definition_parses():
    StrategyDef.model_validate(SEED_RSI_DEF)


def test_rsi_30_70_buy_and_sell_masks():
    d = StrategyDef.model_validate(SEED_RSI_DEF)
    low = rsi_df(25)
    assert buy_mask(d, low).iloc[-1] and not sell_mask(d, low).iloc[-1]
    high = rsi_df(75)
    assert sell_mask(d, high).iloc[-1] and not buy_mask(d, high).iloc[-1]


def test_crosses_above():
    df = make_df([1, 2, 3])
    c = Condition(left=ind("close"), op="crosses_above", right=num(2))
    assert condition_mask(c, df).tolist() == [False, False, True]


def test_crosses_below_and_nan_false():
    df = make_df([3, 2, 1])
    c = Condition(left=ind("close"), op="crosses_below", right=num(2))
    assert condition_mask(c, df).tolist() == [False, False, True]
    c2 = Condition(left=ind("sma", period=2), op="above", right=num(0))
    assert condition_mask(c2, df).tolist() == [False, True, True]


def test_all_vs_any():
    df = make_df([10, 10, 10])
    t = Condition(left=ind("close"), op="above", right=num(5))
    f = Condition(left=ind("close"), op="below", right=num(5))
    assert not buy_mask(StrategyDef(buy_all=[t, f], sell_any=[t]), df).any()
    assert sell_mask(StrategyDef(buy_all=[t], sell_any=[f, t]), df).all()


def test_strength_rsi_27_vs_30():
    d = StrategyDef.model_validate(SEED_RSI_DEF)
    s = strength(d, rsi_df(27))
    assert s.iloc[-1] == pytest.approx(0.1, abs=1e-3)


def test_strength_zero_right_and_above():
    df = make_df([1, 2, 3])
    c = Condition(left=ind("close"), op="above", right=num(0))
    d = StrategyDef(buy_all=[c], sell_any=[c])
    assert strength(d, df).tolist() == [1.0, 2.0, 3.0]
    c2 = Condition(left=ind("close"), op="above", right=num(2))
    d2 = StrategyDef(buy_all=[c2], sell_any=[c2])
    assert strength(d2, df).iloc[-1] == pytest.approx(0.5)


def test_close_operand_uses_adj_close():
    df = make_df([100.0], adj=[50.0])
    assert operand_series(ind("close"), df).iloc[0] == 50
    df2 = make_df([100.0], adj=[50.0])
    df2["high"] = 110.0
    assert operand_series(ind("high"), df2).iloc[0] == pytest.approx(55)


def test_avg_volume():
    df = make_df([1, 2, 3])
    s = operand_series(ind("avg_volume", period=2), df)
    assert np.isnan(s.iloc[0]) and s.iloc[-1] == 1000


def test_operand_validation():
    with pytest.raises(ValidationError):
        Operand(kind="number")
    with pytest.raises(ValidationError):
        Operand(kind="indicator")


def test_new_indicators_use_adjusted_prices_and_validate():
    df = make_df([10.0, 8.0, 9.0, 12.0], adj=[5.0, 4.0, 4.5, 6.0])
    assert operand_series(ind("lowest_low", period=3), df).iloc[-1] == pytest.approx(4.0)
    assert operand_series(ind("highest_high", period=2), df).iloc[-1] == pytest.approx(4.5)
    assert operand_series(ind("days_since_low", period=4), df).iloc[-1] == 2
    assert not np.isnan(operand_series(ind("volatility", period=2), df).iloc[-1])
    for name in ("lowest_low", "highest_high", "days_since_low", "volatility"):
        with pytest.raises(ValueError):
            Operand(kind="indicator", indicator=name)
