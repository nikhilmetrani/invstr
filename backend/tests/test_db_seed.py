from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from invstr.app_settings import get_app_settings, update_app_settings
from invstr.models import CashEntry, Strategy, Watchlist
from invstr.money import D
from invstr.seed import seed


def test_seed_creates_starting_deposit_once(s):
    seed(s, date(2026, 11, 23))
    seed(s, date(2026, 11, 24))
    deposits = s.scalars(select(CashEntry).where(CashEntry.kind == "DEPOSIT")).all()
    assert len(deposits) == 1
    assert deposits[0].amount == Decimal("100000.00") and deposits[0].currency == "CAD"
    assert deposits[0].date == date(2026, 11, 23)


def test_seed_creates_active_rsi_strategy_and_main_watchlist(s):
    seed(s, date(2026, 11, 23))
    st = s.scalars(select(Strategy)).one()
    assert st.name == "RSI 30/70" and st.active
    assert st.definition["stop_pct"] == 10
    assert s.scalars(select(Watchlist)).one().name == "Main"


def test_decimal_roundtrip(s):
    s.add(CashEntry(date=date(2026, 11, 23), currency="CAD", amount=D("0.10") + D("0.20"),
                    kind="DEPOSIT", note=""))
    s.commit()
    s.expire_all()
    assert s.scalars(select(CashEntry)).one().amount == Decimal("0.30")
    raw = s.execute(text("select amount from cash_entries")).scalar_one()
    assert raw == "0.30"


def test_foreign_keys_on(s):
    assert s.execute(text("pragma foreign_keys")).scalar_one() == 1


def test_settings_defaults_and_validation(s):
    assert get_app_settings(s).risk_pct == Decimal("1.0")
    assert update_app_settings(s, risk_pct=Decimal(2)).risk_pct == Decimal(2)
    assert get_app_settings(s).risk_pct == Decimal(2)
    with pytest.raises(ValueError):
        update_app_settings(s, risk_pct=Decimal(0))
    with pytest.raises(ValueError):
        update_app_settings(s, bogus=1)


def test_busy_timeout_set(engine):
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
