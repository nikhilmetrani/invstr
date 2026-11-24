from datetime import date
from types import SimpleNamespace as NS

import pytest

from invstr.data.ibkr import IbkrSource
from invstr.data.types import SourceUnavailable, SymbolRef


class FakeIB:
    connections = 0
    refuse = False

    async def connectAsync(self, host, port, clientId, timeout, readonly):
        FakeIB.connections += 1
        if FakeIB.refuse:
            raise ConnectionRefusedError("refused")

    async def reqHistoricalDataAsync(self, contract, **kw):
        if contract.symbol == "BAD":
            raise RuntimeError("no security definition")
        if contract.symbol == "NOADJ" and kw["whatToShow"] == "ADJUSTED_LAST":
            return []
        scale = 0.5 if kw["whatToShow"] == "ADJUSTED_LAST" else 1.0
        return [NS(date=date(2026, 11, d), open=10, high=12, low=9, close=11 * scale, volume=7)
                for d in (16, 17)]

    def disconnect(self):
        pass


@pytest.fixture
def fake_ib(monkeypatch):
    import ib_async

    FakeIB.connections, FakeIB.refuse = 0, False
    monkeypatch.setattr(ib_async, "IB", FakeIB)
    return FakeIB


def test_ibkr_fetch_bars_many_uses_one_connection(fake_ib):
    refs = [SymbolRef("AAA", "USD"), SymbolRef("BAD", "USD"), SymbolRef("NOADJ", "USD"),
            SymbolRef("BBB", "CAD", "TSE")]
    got = IbkrSource("h", 1, 21).fetch_bars_many(refs, date(2026, 11, 16), date(2026, 11, 17))
    assert fake_ib.connections == 1
    assert set(got) == {refs[0], refs[3]}  # failing refs are left out
    assert [(b.date, b.high, b.low, b.close, b.adj_close, b.volume) for b in got[refs[0]]] == [
        (date(2026, 11, 16), 12, 9, 11, 5.5, 7), (date(2026, 11, 17), 12, 9, 11, 5.5, 7)]


def test_ibkr_fetch_bars_many_raises_when_the_gateway_is_down(fake_ib):
    fake_ib.refuse = True
    with pytest.raises(SourceUnavailable):
        IbkrSource("h", 1, 21).fetch_bars_many([SymbolRef("AAA", "USD")], date(2026, 11, 16),
                                               date(2026, 11, 17))
