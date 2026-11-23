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
