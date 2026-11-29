from datetime import date, datetime

from invstr.data.types import SourceUnavailable
from invstr.day.check import format_report, last_weekday
from invstr.day.data import MinuteBar, ScanHit


class FakeSrc:
    name = "ibkr"
    last_market_data_type = 3

    def fetch_minutes(self, ref, day, bar_minutes=1):
        if ref.ticker == "RY":
            raise SourceUnavailable("ibkr: timeout")
        return [MinuteBar(datetime(2026, 11, 20, 14, 30), 1, 1, 1, 1, 1)]

    def scan(self, market, limit, side="UP"):
        if market == "CA":
            return []
        return [ScanHit("AAA", "USD", "NASDAQ", None, None, "x")]


def test_report_lines():
    out = format_report(FakeSrc(), date(2026, 11, 21))  # Saturday -> Friday 11-20
    assert "AAPL: OK, 1 bars on 2026-11-20, delayed" in out
    assert "RY: FAILED (ibkr: timeout)" in out
    assert "scan US: OK, 1 rows, first AAA" in out
    assert "scan CA: no rows" in out


def test_last_weekday():
    assert last_weekday(date(2026, 11, 22)) == date(2026, 11, 20)
