from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from invstr.calendar import (
    exchange_open,
    is_run_day,
    latest_completed_session,
    next_fill_date,
    run_days,
)

TOR = ZoneInfo("America/Toronto")


def test_weekend_fills_monday():
    assert next_fill_date(datetime(2026, 11, 21, 10, tzinfo=TOR), "USD") == date(2026, 11, 23)


def test_premarket_fills_today():
    assert next_fill_date(datetime(2026, 11, 23, 8, tzinfo=TOR), "USD") == date(2026, 11, 23)


def test_after_open_fills_tomorrow():
    assert next_fill_date(datetime(2026, 11, 23, 10, tzinfo=TOR), "USD") == date(2026, 11, 24)


def test_us_thanksgiving():
    d = date(2026, 11, 26)
    assert exchange_open("USD", d) is False
    assert exchange_open("CAD", d) is True
    assert is_run_day(d) is True


def test_us_order_skips_thanksgiving():
    assert next_fill_date(datetime(2026, 11, 25, 12, tzinfo=TOR), "USD") == date(2026, 11, 27)


def test_christmas_closed_both():
    assert is_run_day(date(2026, 12, 25)) is False


def test_latest_completed_session():
    assert latest_completed_session(datetime(2026, 11, 21, 10, tzinfo=TOR)) == date(2026, 11, 20)
    assert latest_completed_session(datetime(2026, 11, 23, 16, 59, tzinfo=TOR)) == date(2026, 11, 20)
    assert latest_completed_session(datetime(2026, 11, 23, 17, tzinfo=TOR)) == date(2026, 11, 23)


def test_year_boundary():
    assert next_fill_date(datetime(2026, 12, 31, 12, tzinfo=TOR), "USD") == date(2027, 1, 4)


def test_converts_other_timezone_to_toronto():
    # 2026-11-23 12:00 UTC = 07:00 Toronto -> still premarket
    assert next_fill_date(datetime(2026, 11, 23, 12, tzinfo=ZoneInfo("UTC")), "USD") == date(2026, 11, 23)


def test_run_days_inclusive():
    assert run_days(date(2026, 11, 25), date(2026, 11, 29)) == [
        date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27),
    ]


def test_errors():
    with pytest.raises(ValueError):
        next_fill_date(datetime(2026, 11, 23, 8), "USD")
    with pytest.raises(ValueError):
        latest_completed_session(datetime(2026, 11, 23, 8))
    with pytest.raises(ValueError):
        exchange_open("EUR", date(2026, 11, 23))
    with pytest.raises(ValueError):
        next_fill_date(datetime(2026, 11, 23, 8, tzinfo=TOR), "EUR")
