from datetime import date

import pytest
from sqlalchemy import select

from invstr.data import store
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.models import Bar, Symbol
from tests.fakes import FakeSource, make_bars

START, END = date(2026, 11, 2), date(2026, 11, 13)


def test_store_history_only_for_symbols_without_bars(s):
    sym = Symbol(ticker="AAPL", exchange="NASDAQ", currency="USD")
    s.add(sym)
    s.commit()
    bars = make_bars(START, [10.0, 11.0, float("nan"), 12.0])
    assert store.store_history(s, sym, bars, "fake") == 3
    rows = s.execute(select(Bar).where(Bar.symbol_id == sym.id)).scalars().all()
    assert len(rows) == 3 and {r.source for r in rows} == {"fake"}
    with pytest.raises(ValueError, match="symbol already has bars"):
        store.store_history(s, sym, bars, "fake")


class Batch(FakeSource):
    def __init__(self, name, bars, down=False):
        super().__init__(name, bars, down=down)
        self.many_calls = []

    def fetch_bars_many(self, refs, start, end):
        self.many_calls.append([r.ticker for r in refs])
        if self.down:
            raise SourceUnavailable("down")
        return {r: self.bars[r.ticker] for r in refs if r.ticker in self.bars}


def test_fetch_history_many_falls_back_per_stock():
    a, b, c = (SymbolRef(t, "USD") for t in ("A", "B", "C"))
    batch = Batch("first", {"A": make_bars(START, [1.0, 2.0])})
    single = FakeSource("second", {"B": make_bars(START, [3.0])})
    got = store.fetch_history_many([batch, single], [a, b, c], START, END)
    assert batch.many_calls == [["A", "B", "C"]]
    assert [x[0] for x in single.calls] == ["B", "C"]  # only what the batch lacked
    assert set(got) == {a, b}
    assert got[a][1] == "first" and len(got[a][0]) == 2 and got[b][1] == "second"


def test_fetch_history_many_skips_a_down_batch_source():
    a = SymbolRef("A", "USD")
    down = Batch("first", {}, down=True)
    single = FakeSource("second", {"A": make_bars(START, [3.0])})
    assert store.fetch_history_many([down, single], [a], START, END)[a][1] == "second"
