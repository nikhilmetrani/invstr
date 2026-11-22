import numpy as np
import pandas as pd

from invstr.indicators import ema, rsi, sma


def reference_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    vals = list(close)
    out = [float("nan")] * len(vals)
    gains = [max(vals[i] - vals[i - 1], 0.0) for i in range(1, len(vals))]
    losses = [max(vals[i - 1] - vals[i], 0.0) for i in range(1, len(vals))]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(vals)):
        if i > period:
            avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
            avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        if avg_g == 0 and avg_l == 0:
            out[i] = 50.0
        elif avg_l == 0:
            out[i] = 100.0
        else:
            out[i] = 100 - 100 / (1 + avg_g / avg_l)
    return pd.Series(out, index=close.index)


def test_rsi_matches_reference_loop():
    close = pd.Series(np.random.default_rng(1).normal(0, 1, 300).cumsum() + 100)
    pd.testing.assert_series_equal(rsi(close), reference_rsi(close), check_names=False, atol=1e-9)


def test_rsi_does_not_mutate_input_and_keeps_index():
    idx = pd.date_range("2024-01-01", periods=30)
    close = pd.Series(np.arange(30, dtype=float) ** 1.1, index=idx)
    before = close.copy()
    out = rsi(close)
    pd.testing.assert_series_equal(close, before)
    assert out.index.equals(idx)


def test_rsi_extremes():
    assert rsi(pd.Series(np.arange(1.0, 41.0))).iloc[-1] == 100
    assert rsi(pd.Series(np.arange(40.0, 0.0, -1.0))).iloc[-1] == 0
    assert rsi(pd.Series([10.0] * 40)).iloc[-1] == 50


def test_rsi_warmup_nan():
    out = rsi(pd.Series(np.random.default_rng(2).normal(0, 1, 30).cumsum() + 100))
    assert out[:14].isna().all()
    assert not pd.isna(out.iloc[14])


def test_sma_ema_basic():
    pd.testing.assert_series_equal(
        sma(pd.Series([1.0, 2, 3, 4]), 2), pd.Series([np.nan, 1.5, 2.5, 3.5])
    )
    e = ema(pd.Series([1.0, 2, 3, 4, 5]), 3)
    assert e[:2].isna().all() and not e[2:].isna().any()
