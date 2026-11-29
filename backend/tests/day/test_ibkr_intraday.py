from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from invstr.data.types import SourceUnavailable
from invstr.day.ibkr_intraday import IbkrIntraday, merge_scans, parse_bars, scan_hits


def row(symbol, currency="USD", primary="NASDAQ"):
    c = SimpleNamespace(symbol=symbol, currency=currency, primaryExchange=primary, secType="STK")
    return SimpleNamespace(contractDetails=SimpleNamespace(contract=c))


def test_scan_hits_reason_and_fields():
    hits = scan_hits([row("AAA"), row("RY", "CAD", "TSE")], "top gainer")
    assert (hits[1].ticker, hits[1].currency, hits[1].exchange) == ("RY", "CAD", "TSE")
    assert hits[0].gap_pct is None and hits[0].reason == "top gainer"


def test_merge_dedupes_keeping_both_reasons_and_limits():
    gain = scan_hits([row("AAA"), row("BBB")], "top gainer")
    vol = scan_hits([row("BBB"), row("CCC")], "most active")
    merged = merge_scans([gain, vol], 10)
    assert [h.ticker for h in merged] == ["AAA", "BBB", "CCC"]
    assert merged[1].reason == "top gainer, most active"
    assert [h.ticker for h in merge_scans([gain, vol], 2)] == ["AAA", "BBB"]


def test_parse_bars_drops_bad_and_outside_hours():
    def b(h, m, o=10.0, vol=5):
        return SimpleNamespace(
            date=datetime(2026, 11, 16, h, m, tzinfo=UTC), open=o, high=11.0, low=9.0, close=10.5, volume=vol
        )

    raw = [b(14, 29), b(14, 30), b(14, 31, o=float("nan")), b(14, 32, vol=-1), b(21, 0)]
    bars = parse_bars(raw, date(2026, 11, 16))
    assert [x.ts.isoformat() for x in bars] == ["2026-11-16T14:30:00", "2026-11-16T14:32:00"]
    assert bars[1].volume == 0 and bars[0].ts.tzinfo is None


def test_max_history_and_unknown_market():
    s = IbkrIntraday("h", 1, 21)
    assert s.max_history_days(1) == 60 and s.max_history_days(5) == 60
    with pytest.raises(SourceUnavailable):
        s.scan("XX", 5)


class FakeIB:
    """Stands in for ib_async.IB: counts connections; bars per ticker, `boom` tickers raise."""

    connections = 0
    refuse = False

    def __init__(self):
        self.bars, self.boom = FakeIB.bars, FakeIB.boom

    async def connectAsync(self, host, port, clientId, timeout, readonly):
        FakeIB.connections += 1
        if FakeIB.refuse:
            raise ConnectionRefusedError("refused")

    def reqMarketDataType(self, mdt):
        pass

    async def reqHistoricalDataAsync(self, contract, **kw):
        if contract.symbol in self.boom:
            raise RuntimeError("no security definition")
        return self.bars.get(contract.symbol, [])

    def disconnect(self):
        pass


@pytest.fixture
def fake_ib(monkeypatch):
    import ib_async

    def bar(m):
        return SimpleNamespace(date=datetime(2026, 11, 16, 14, 30 + m, tzinfo=UTC), open=10.0,
                               high=11.0, low=9.0, close=10.5, volume=5)

    FakeIB.connections, FakeIB.refuse = 0, False
    FakeIB.bars = {"AAA": [bar(0), bar(1)], "BBB": [bar(0)]}
    FakeIB.boom = {"BAD"}
    monkeypatch.setattr(ib_async, "IB", FakeIB)
    return FakeIB


def test_fetch_minutes_many_uses_one_connection(fake_ib):
    from invstr.data.types import SymbolRef

    refs = [SymbolRef("AAA", "USD"), SymbolRef("BBB", "USD"), SymbolRef("BAD", "USD"),
            SymbolRef("NONE", "USD")]
    got = IbkrIntraday("h", 1, 21).fetch_minutes_many(refs, date(2026, 11, 16))
    assert fake_ib.connections == 1
    assert [len(got[r]) for r in refs[:2]] == [2, 1] and got[refs[3]] == []
    assert isinstance(got[refs[2]], SourceUnavailable)
    assert "no security definition" in str(got[refs[2]])


def test_fetch_minutes_many_raises_when_the_gateway_is_down(fake_ib):
    from invstr.data.types import SymbolRef

    fake_ib.refuse = True
    with pytest.raises(SourceUnavailable):
        IbkrIntraday("h", 1, 21).fetch_minutes_many([SymbolRef("AAA", "USD")],
                                                    date(2026, 11, 16))
    assert fake_ib.connections == 1


def test_fetch_minutes_days_asks_a_week_per_request_over_one_connection(fake_ib, monkeypatch):
    from invstr.data.types import SymbolRef

    def bar(day, m):
        return SimpleNamespace(date=datetime(2026, 11, day, 14, 30 + m, tzinfo=UTC), open=10.0,
                               high=11.0, low=9.0, close=10.5, volume=5)

    asked = []
    real = FakeIB.reqHistoricalDataAsync

    async def spy(self, contract, **kw):
        asked.append((contract.symbol, kw["durationStr"], kw["endDateTime"].date()))
        return await real(self, contract, **kw)

    monkeypatch.setattr(FakeIB, "reqHistoricalDataAsync", spy)
    fake_ib.bars = {"AAA": [bar(16, 0), bar(17, 0), bar(17, 1), bar(26, 0)]}
    days = [date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 26)]
    refs = [SymbolRef("AAA", "USD"), SymbolRef("BAD", "USD")]
    got = IbkrIntraday("h", 1, 21).fetch_minutes_days({r: days for r in refs})
    assert fake_ib.connections == 1
    assert {d: len(b) for d, b in got[refs[0]].items()} == {
        date(2026, 11, 16): 1, date(2026, 11, 17): 2, date(2026, 11, 26): 1}
    assert got[refs[1]] == {}  # its requests failed; another source can try
    assert asked[:2] == [("AAA", "2 D", date(2026, 11, 17)), ("AAA", "1 D", date(2026, 11, 26))]


def test_one_stalled_request_fails_the_whole_batch_at_once(fake_ib, monkeypatch):
    import asyncio

    from invstr.data.types import SymbolRef
    from invstr.day import ibkr_intraday

    monkeypatch.setattr(ibkr_intraday, "REQUEST_TIMEOUT", 0.05)
    asked, timeouts = [], []

    async def slow(self, contract, **kw):
        asked.append(contract.symbol)
        timeouts.append(kw["timeout"])
        if contract.symbol == "HANG":  # ib_async: waits out its timeout, then returns []
            await asyncio.sleep(kw["timeout"])
            return []
        return self.bars.get(contract.symbol, [])

    monkeypatch.setattr(FakeIB, "reqHistoricalDataAsync", slow)
    refs = [SymbolRef("AAA", "USD"), SymbolRef("HANG", "USD"), SymbolRef("BBB", "USD")]
    with pytest.raises(SourceUnavailable, match="didn't answer in time"):
        IbkrIntraday("h", 1, 21).fetch_minutes_many(refs, date(2026, 11, 16))
    assert "BBB" not in asked  # nothing more was asked once the gateway stalled
    assert set(timeouts) == {0.05}  # ib_async's own timeout is used (it cancels the request)


def test_an_empty_answer_that_came_quickly_is_just_no_bars(fake_ib, monkeypatch):
    from invstr.data.types import SymbolRef

    got = IbkrIntraday("h", 1, 21).fetch_minutes_many([SymbolRef("NONE", "USD")],
                                                      date(2026, 11, 16))
    assert list(got.values()) == [[]]


def test_scan_hits_and_merge_keep_the_company_name():
    r = row("AAA")
    r.contractDetails.longName = "Alpha Inc."
    hits = scan_hits([r, row("BBB")], "top gainer")
    assert hits[0].name == "Alpha Inc." and hits[1].name == ""
    merged = merge_scans([hits, scan_hits([r], "most active")], 10)
    assert merged[0].name == "Alpha Inc." and merged[0].reason == "top gainer, most active"


@pytest.mark.parametrize("side, codes", [
    ("UP", ["TOP_PERC_GAIN", "HOT_BY_VOLUME"]), ("DOWN", ["TOP_PERC_LOSE", "HOT_BY_VOLUME"])])
def test_ibkr_scan_codes_per_side(monkeypatch, side, codes):
    import asyncio
    asked = []

    class IB:
        def reqMarketDataType(self, _): pass

        async def reqScannerDataAsync(self, sub):
            asked.append(sub.scanCode)
            return []

    monkeypatch.setattr(IbkrIntraday, "_run", lambda self, work: asyncio.run(work(IB())))
    IbkrIntraday("h", 1, 21).scan("US", 5, side=side)
    assert asked == codes
