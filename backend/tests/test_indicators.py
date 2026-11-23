import numpy as np
import pandas as pd
import pytest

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


def test_lowest_low_and_highest_high_exclude_today():
    from invstr.indicators import highest_high, lowest_low
    low = pd.Series([5.0, 3.0, 4.0, 6.0, 2.0])
    lo = lowest_low(low, 3)
    assert np.isnan(lo.iloc[2])  # needs 3 earlier days
    assert list(lo.iloc[3:]) == [3.0, 3.0]  # day 4 looks at days 1-3, day 5 at days 2-4
    high = pd.Series([1.0, 4.0, 2.0, 3.0, 9.0])
    assert list(highest_high(high, 2).iloc[2:]) == [4.0, 4.0, 3.0]


def test_days_since_low():
    from invstr.indicators import days_since_low
    low = pd.Series([5.0, 3.0, 4.0, 6.0, 7.0, 1.0, 2.0])
    d = days_since_low(low, 4)
    assert np.isnan(d.iloc[2])
    # windows of 4 ending at each day: [5,3,4,6] low at idx1 -> 2 days ago; [3,4,6,7] -> 3;
    # [4,6,7,1] -> 0 (today); [6,7,1,2] -> 1
    assert list(d.iloc[3:]) == [2.0, 3.0, 0.0, 1.0]
    # a tie keeps the most recent low
    assert days_since_low(pd.Series([2.0, 1.0, 1.0]), 3).iloc[-1] == 0


def test_volatility_is_annualized_percent():
    from invstr.indicators import volatility
    flat = volatility(pd.Series([100.0] * 25), 20)
    assert np.isnan(flat.iloc[19]) and flat.iloc[20] == 0  # 20 returns need 21 prices
    alt = pd.Series([100.0, 110.0] * 15)
    r = np.log(110 / 100)
    expected = np.std([r, -r] * 10, ddof=1) * np.sqrt(252) * 100
    assert volatility(alt, 20).iloc[-1] == pytest.approx(expected)
