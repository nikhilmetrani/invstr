import numpy as np
import pandas as pd


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder RSI. Positions 0..period-1 are NaN; first value at position `period`."""
    values = close.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) > period:
        delta = np.diff(values)
        gains = np.maximum(delta, 0.0)
        losses = np.maximum(-delta, 0.0)
        avg_g = gains[:period].mean()
        avg_l = losses[:period].mean()
        for i in range(period, len(values)):
            if i > period:
                avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
                avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
            if avg_g == 0 and avg_l == 0:
                out[i] = 50.0
            elif avg_l == 0:
                out[i] = 100.0
            else:
                out[i] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return pd.Series(out, index=close.index)


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean().where(pd.Series(np.arange(len(s)) >= n - 1, index=s.index))
