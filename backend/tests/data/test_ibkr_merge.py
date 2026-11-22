from datetime import date
from types import SimpleNamespace as NS

import pytest

from invstr.data.ibkr import _merge_adjusted
from invstr.data.types import SourceUnavailable


def ib_bar(d, c, v=10):
    return NS(date=d, open=c, high=c, low=c, close=c, volume=v)


S, E = date(2026, 11, 16), date(2026, 11, 18)


def test_merge_uses_adjusted_close_and_trims_range():
    t = [ib_bar(date(2026, 11, 13), 9), ib_bar(date(2026, 11, 16), 100), ib_bar(date(2026, 11, 17), 101)]
    a = [ib_bar(date(2026, 11, 13), 4), ib_bar(date(2026, 11, 16), 50), ib_bar(date(2026, 11, 17), 50.5)]
    out = _merge_adjusted(t, a, S, E)
    assert [(b.date, b.close, b.adj_close) for b in out] == [
        (date(2026, 11, 16), 100.0, 50.0),
        (date(2026, 11, 17), 101.0, 50.5),
    ]


def test_empty_adjusted_is_unavailable():
    with pytest.raises(SourceUnavailable):
        _merge_adjusted([ib_bar(date(2026, 11, 16), 100)], [], S, E)


def test_adjusted_missing_a_trades_date_is_unavailable():
    t = [ib_bar(date(2026, 11, 16), 100), ib_bar(date(2026, 11, 17), 101)]
    with pytest.raises(SourceUnavailable):
        _merge_adjusted(t, [ib_bar(date(2026, 11, 16), 50)], S, E)


def test_adjusted_gap_outside_range_is_ignored():
    t = [ib_bar(date(2026, 11, 13), 9), ib_bar(date(2026, 11, 16), 100)]
    assert len(_merge_adjusted(t, [ib_bar(date(2026, 11, 16), 50)], S, E)) == 1
