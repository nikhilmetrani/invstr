from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from invstr.day import indicators as ix

# 2026-11-23 09:30 Toronto (EST) = 14:30 UTC
OPEN = datetime(2026, 11, 23, 14, 30)


def bars(rows, start=OPEN, step=1):
    idx = pd.DatetimeIndex([start + timedelta(minutes=step * i) for i in range(len(rows))], name="ts")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx)
    df["source"] = "yahoo"
    return df


def test_vwap_hand_computed():
    df = bars([(10, 12, 9, 11, 100), (11, 13, 10, 12, 200), (12, 12, 12, 12, 100)])
    # typical: 32/3, 35/3, 12 ; cumulative pv / cumulative volume
    v = ix.vwap(df)
    assert v.iloc[0] == pytest.approx(32 / 3)
    assert v.iloc[1] == pytest.approx((100 * 32 / 3 + 200 * 35 / 3) / 300)
    assert v.iloc[2] == pytest.approx((100 * 32 / 3 + 200 * 35 / 3 + 100 * 12) / 400)


def test_opening_range_nan_until_complete_then_fixed():
    rows = [(10, 10 + i, 9 - i, 10, 100) for i in range(8)]
    df = bars(rows)
    hi, lo = ix.opening_range_high(df, 5), ix.opening_range_low(df, 5)
    assert hi.iloc[:5].isna().all() and lo.iloc[:5].isna().all()
    assert (hi.iloc[5:] == 14).all()  # max high of bars 0..4
    assert (lo.iloc[5:] == 5).all()


def test_minutes_since_open_and_day_extremes():
    df = bars([(10, 11, 9, 10, 1), (10, 12, 8, 10, 1), (10, 11, 9, 10, 1)])
    assert list(ix.minutes_since_open(df)) == [0, 1, 2]
    assert list(ix.day_high(df)) == [11, 12, 12]
    assert list(ix.day_low(df)) == [9, 8, 8]


def test_relative_volume_against_two_prior_sessions():
    d1 = bars([(1, 1, 1, 1, 100), (1, 1, 1, 1, 100)], start=datetime(2026, 11, 19, 14, 30))
    d2 = bars([(1, 1, 1, 1, 300), (1, 1, 1, 1, 100)], start=datetime(2026, 11, 20, 14, 30))
    history = pd.concat([d1, d2])
    df = bars([(1, 1, 1, 1, 400), (1, 1, 1, 1, 200), (1, 1, 1, 1, 50)])
    rv = ix.relative_volume(df, history, 2)
    assert rv.iloc[0] == pytest.approx(400 / 200)  # avg(100, 300)
    assert rv.iloc[1] == pytest.approx(600 / 300)  # avg(200, 400)
    assert np.isnan(rv.iloc[2])  # no prior session has minute 2
    assert ix.relative_volume(df, history.iloc[0:0], 2).isna().all()


def test_gap_pct():
    df = bars([(103, 104, 102, 103, 1), (103, 104, 102, 103, 1)])
    assert ix.gap_pct(df, 100).tolist() == pytest.approx([3.0, 3.0])
    assert ix.gap_pct(df, None).isna().all()
