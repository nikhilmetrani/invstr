from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from invstr.data import store
from invstr.data.types import Bar as DBar
from invstr.models import Bar, FxRate, Symbol
from tests.fakes import FakeSource, make_bars


@pytest.fixture
def aapl(s):
    sym = Symbol(ticker="AAPL", exchange="NASDAQ", currency="USD")
    s.add(sym)
    s.commit()
    return sym


def test_fallback_to_second_source_when_first_down(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103, 104])  # Mon-Fri
    ibkr = FakeSource("ibkr", down=True)
    yahoo = FakeSource("yahoo", bars={"AAPL": bars})
    r = store.ensure_bars(s, aapl, date(2026, 11, 20), [ibkr, yahoo])
    assert r.source == "yahoo" and r.new_bars == 5 and not r.missing
    rows = s.execute(select(Bar)).scalars().all()
    assert len(rows) == 5 and {x.source for x in rows} == {"yahoo"}


def test_empty_result_moves_to_next_source(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103, 104])
    r = store.ensure_bars(
        s, aapl, date(2026, 11, 20), [FakeSource("ibkr"), FakeSource("yahoo", bars={"AAPL": bars})]
    )
    assert r.source == "yahoo"


def test_incremental_fetch_requests_only_recent_window(s, aapl):
    bars = make_bars(date(2026, 11, 2), [100 + i for i in range(10)])  # through Fri 11-13
    src = FakeSource("ibkr", bars={"AAPL": bars})
    store.ensure_bars(s, aapl, date(2026, 11, 13), [src])
    assert src.calls[0][1] == date(2026, 11, 13) - timedelta(days=3650)
    store.ensure_bars(s, aapl, date(2026, 11, 13), [src])
    assert src.calls[1] == ("AAPL", date(2026, 11, 8), date(2026, 11, 13))
    assert len(src.calls) == 2


def test_adjustment_change_triggers_full_refetch(s, aapl):
    old = make_bars(date(2026, 11, 2), [100] * 10)
    store.ensure_bars(s, aapl, date(2026, 11, 13), [FakeSource("ibkr", bars={"AAPL": old})])
    new = make_bars(date(2026, 11, 2), [100] * 10, adj=[50] * 10)
    src = FakeSource("ibkr", bars={"AAPL": new})
    store.ensure_bars(s, aapl, date(2026, 11, 13), [src])
    assert len(src.calls) == 2  # incremental, then full
    assert src.calls[1][1] == date(2026, 11, 13) - timedelta(days=3650)
    rows = s.execute(select(Bar)).scalars().all()
    assert len(rows) == 10 and all(r.adj_close == 50 for r in rows)


def test_tiny_adj_difference_does_not_refetch(s, aapl):
    old = make_bars(date(2026, 11, 2), [100] * 10)
    store.ensure_bars(s, aapl, date(2026, 11, 13), [FakeSource("ibkr", bars={"AAPL": old})])
    new = make_bars(date(2026, 11, 2), [100] * 10, adj=[100.005] * 10)
    src = FakeSource("ibkr", bars={"AAPL": new})
    store.ensure_bars(s, aapl, date(2026, 11, 13), [src])
    assert len(src.calls) == 1


def test_missing_when_no_source_has_the_day(s, aapl):
    r = store.ensure_bars(
        s, aapl, date(2026, 11, 20), [FakeSource("ibkr", down=True), FakeSource("yahoo", down=True)]
    )
    assert r.missing and r.source is None and r.new_bars == 0


def test_missing_when_source_lacks_through_day(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103])  # no Fri 11-20
    r = store.ensure_bars(s, aapl, date(2026, 11, 20), [FakeSource("yahoo", bars={"AAPL": bars})])
    assert r.source == "yahoo" and r.missing


def test_not_missing_on_exchange_holiday(s, aapl):
    r = store.ensure_bars(s, aapl, date(2026, 11, 26), [FakeSource("ibkr", down=True)])  # Thanksgiving
    assert not r.missing


def test_nan_bars_are_not_stored(s, aapl):
    good = make_bars(date(2026, 11, 16), [100, 101])
    nan = DBar(date(2026, 11, 18), float("nan"), 1, 1, float("nan"), float("nan"), 5)
    store.ensure_bars(s, aapl, date(2026, 11, 18), [FakeSource("y", bars={"AAPL": good + [nan]})])
    assert len(s.execute(select(Bar)).scalars().all()) == 2


def test_get_frame_drops_non_finite_rows_and_orders(s, aapl):
    bars = make_bars(date(2026, 11, 2), [100 + i for i in range(10)])
    store.ensure_bars(s, aapl, date(2026, 11, 13), [FakeSource("y", bars={"AAPL": bars})])
    s.add(Bar(symbol_id=aapl.id, date=date(2026, 11, 14), open=1, high=1, low=1,
              close=float("inf"), adj_close=float("inf"), volume=1, source="y"))
    s.commit()
    df = store.get_frame(s, aapl.id, date(2026, 11, 20))
    assert list(df.columns) == ["open", "high", "low", "close", "adj_close", "volume"]
    assert len(df) == 10 and df.index.is_monotonic_increasing and df.notna().all().all()
    assert len(store.get_frame(s, aapl.id, date(2026, 11, 13), lookback=3)) == 3


def test_bar_on_and_last_close_on_or_before(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103, 104])
    store.ensure_bars(s, aapl, date(2026, 11, 20), [FakeSource("y", bars={"AAPL": bars})])
    assert store.bar_on(s, aapl.id, date(2026, 11, 17)).close == 101
    assert store.bar_on(s, aapl.id, date(2026, 11, 21)) is None
    assert store.last_close_on_or_before(s, aapl.id, date(2026, 11, 22)).close == 104
    assert store.last_close_on_or_before(s, aapl.id, date(2026, 1, 1)) is None


def test_fx_fetches_and_is_fresh(s):
    src = FakeSource("ibkr", fx={date(2026, 11, 20): D("1.4012")})
    r = store.ensure_fx(s, date(2026, 11, 20), [src])
    assert (r.rate, r.rate_date, r.stale, r.source) == (D("1.4012"), date(2026, 11, 20), False, "ibkr")


def test_fx_uses_last_known_and_flags_stale(s):
    s.add(FxRate(date=date(2026, 11, 20), usd_cad=D("1.40"), source="ibkr"))
    s.commit()
    r = store.ensure_fx(s, date(2026, 11, 23), [FakeSource("ibkr", down=True)])
    assert (r.rate, r.rate_date, r.stale) == (D("1.40"), date(2026, 11, 20), True)


def test_fx_with_no_history_raises(s):
    with pytest.raises(RuntimeError, match="no USD/CAD rate available"):
        store.ensure_fx(s, date(2026, 11, 23), [FakeSource("ibkr", down=True)])


def test_failed_full_refetch_leaves_cache_untouched_and_self_heals(s, aapl):
    old = make_bars(date(2026, 11, 2), [100] * 10)
    store.ensure_bars(s, aapl, date(2026, 11, 13), [FakeSource("ibkr", bars={"AAPL": old})])
    new = make_bars(date(2026, 11, 2), [100] * 10, adj=[50] * 10)

    class FlakyFull(FakeSource):
        def fetch_bars(self, ref, start, end):
            if len(self.calls) >= 1:  # second call = full refetch
                self.calls.append((ref.ticker, start, end))
                from invstr.data.types import SourceUnavailable

                raise SourceUnavailable("full refetch failed")
            return super().fetch_bars(ref, start, end)

    r = store.ensure_bars(s, aapl, date(2026, 11, 13), [FlakyFull("ibkr", bars={"AAPL": new})])
    assert r.source is None and r.new_bars == 0
    assert all(x.adj_close == 100 for x in s.execute(select(Bar)).scalars())

    good = FakeSource("ibkr", bars={"AAPL": new})
    r = store.ensure_bars(s, aapl, date(2026, 11, 13), [good])
    assert r.source == "ibkr" and len(good.calls) == 2
    assert good.calls[1][1] == date(2026, 11, 13) - timedelta(days=3650)
    assert all(x.adj_close == 50 for x in s.execute(select(Bar)).scalars())


# --- F2: split detection on the adjustment refetch ---------------------------------------


def _refetch(s, sym, old_closes, new_closes, new_adj):
    start = date(2026, 11, 2)
    old = make_bars(start, old_closes)
    store.ensure_bars(s, sym, date(2026, 11, 13), [FakeSource("ibkr", bars={"AAPL": old})])
    new = make_bars(start, new_closes, adj=new_adj)
    return store.ensure_bars(s, sym, date(2026, 11, 13), [FakeSource("ibkr", bars={"AAPL": new})])


def test_split_reports_clean_ratio(s, aapl):
    from fractions import Fraction

    r = _refetch(s, aapl, [100] * 10, [50] * 10, [50] * 10)
    assert r.split_ratio == Fraction(2, 1) and not r.history_changed


def test_reverse_split_ratio(s, aapl):
    from fractions import Fraction

    r = _refetch(s, aapl, [10] * 10, [30] * 10, [30] * 10)
    assert r.split_ratio == Fraction(1, 3)


def test_dividend_adjustment_is_not_a_split(s, aapl):
    r = _refetch(s, aapl, [100] * 10, [100] * 10, [99] * 10)
    assert r.split_ratio is None and not r.history_changed


def test_unclean_ratio_flags_history_changed(s, aapl):
    r = _refetch(s, aapl, [50] * 10, [37] * 10, [37] * 10)  # 1.351: 4/3 is 1.3% away
    assert r.split_ratio is None and r.history_changed


def test_no_refetch_reports_nothing(s, aapl):
    r = _refetch(s, aapl, [100] * 10, [100] * 10, [100] * 10)
    assert r.split_ratio is None and not r.history_changed


# --- F5: a missing tail is sought from the next source -----------------------------------


def test_missing_tail_filled_from_fallback(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103, 104])  # Mon-Fri
    ibkr = FakeSource("ibkr", bars={"AAPL": bars[:3]})  # lacks Thu, Fri
    yahoo = FakeSource("yahoo", bars={"AAPL": bars})
    r = store.ensure_bars(s, aapl, date(2026, 11, 20), [ibkr, yahoo])
    assert not r.missing and r.new_bars == 5
    assert r.source == "ibkr+yahoo"
    assert yahoo.calls == [("AAPL", date(2026, 11, 19), date(2026, 11, 20))]
    src = {x.date: x.source for x in s.execute(select(Bar)).scalars()}
    assert src == {**{b.date: "ibkr" for b in bars[:3]}, **{b.date: "yahoo" for b in bars[3:]}}


def test_tail_never_overwrites_overlap_from_other_source(s, aapl):
    ib = make_bars(date(2026, 11, 16), [100, 101, 102])
    other = make_bars(date(2026, 11, 16), [900, 901, 902, 903, 904])  # disagrees on overlap
    yahoo = FakeSource("yahoo", bars={"AAPL": other})
    store.ensure_bars(s, aapl, date(2026, 11, 20), [FakeSource("ibkr", bars={"AAPL": ib}), yahoo])
    rows = {x.date: x for x in s.execute(select(Bar)).scalars()}
    assert [rows[b.date].close for b in ib] == [100, 101, 102]
    assert rows[date(2026, 11, 20)].source == "yahoo"


def test_no_tail_fetch_when_through_present_or_exchange_closed(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102, 103, 104])
    yahoo = FakeSource("yahoo", bars={"AAPL": bars})
    store.ensure_bars(s, aapl, date(2026, 11, 20), [FakeSource("ibkr", bars={"AAPL": bars}), yahoo])
    assert yahoo.calls == []
    # Thanksgiving: ibkr has through-1 only, nothing is missing, so no tail fetch.
    store.ensure_bars(s, aapl, date(2026, 11, 26),
                      [FakeSource("ibkr", bars={"AAPL": bars}), yahoo])
    assert yahoo.calls == []


def test_tail_still_missing_when_fallback_lacks_it(s, aapl):
    bars = make_bars(date(2026, 11, 16), [100, 101, 102])
    r = store.ensure_bars(s, aapl, date(2026, 11, 20),
                          [FakeSource("ibkr", bars={"AAPL": bars}),
                           FakeSource("yahoo", down=True)])
    assert r.missing and r.source == "ibkr"
