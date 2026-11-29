from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from invstr.app_settings import get_app_settings, update_app_settings
from invstr.models import Account, CashEntry, Strategy, Watchlist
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
    st = s.scalar(select(Strategy).order_by(Strategy.id))
    assert st.id == 1 and st.name == "RSI 30/70" and st.active
    assert st.definition["stop_pct"] == 10
    assert s.scalars(select(Watchlist)).one().name == "Main"


def test_decimal_roundtrip(s):
    s.add(Account(id=1, name="Paper account"))
    s.add(CashEntry(account_id=1, date=date(2026, 11, 23), currency="CAD", amount=D("0.10") + D("0.20"),
                    kind="DEPOSIT", note=""))
    s.commit()
    s.expire_all()
    assert s.scalars(select(CashEntry)).one().amount == Decimal("0.30")
    raw = s.execute(text("select amount from cash_entries")).scalar_one()
    assert raw == "0.30"


def test_foreign_keys_on(s):
    assert s.execute(text("pragma foreign_keys")).scalar_one() == 1


def test_settings_defaults_and_validation(s):
    assert get_app_settings(s).starting_cash_cad == Decimal(100000)
    assert update_app_settings(s, starting_cash_cad=Decimal(2)).starting_cash_cad == Decimal(2)
    assert get_app_settings(s).starting_cash_cad == Decimal(2)
    with pytest.raises(ValueError):
        update_app_settings(s, starting_cash_cad="lots")
    with pytest.raises(ValueError):
        update_app_settings(s, bogus=1)


def test_busy_timeout_set(tmp_path, monkeypatch):
    # The driver's own default (timeout=5.0) is 5000 ms; use another value so the test
    # proves make_engine sets it.
    from invstr import db

    monkeypatch.setattr(db, "BUSY_TIMEOUT_MS", 7000)
    eng = db.make_engine(str(tmp_path / "b.db"))
    try:
        with eng.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == 7000
    finally:
        eng.dispose()


def test_starting_deposit_date_is_latest_completed_session():  # M8
    from datetime import datetime

    from invstr.calendar import TORONTO
    from invstr.seed import starting_deposit_date

    sat = datetime(2026, 11, 21, 12, 0, tzinfo=TORONTO)
    assert starting_deposit_date(sat) == date(2026, 11, 20)  # Friday's session
    mon_am = datetime(2026, 11, 23, 10, 0, tzinfo=TORONTO)
    assert starting_deposit_date(mon_am) == date(2026, 11, 20)
    mon_pm = datetime(2026, 11, 23, 18, 0, tzinfo=TORONTO)
    assert starting_deposit_date(mon_pm) == date(2026, 11, 23)


def test_seed_adds_strategy_library_once(s):
    from invstr.strategy.library import LIBRARY, SHORT_LIBRARY
    from invstr.strategy.rules import StrategyDef
    seed(s, date(2026, 11, 23))
    names = [st.name for st in s.scalars(select(Strategy).where(Strategy.kind == "INVESTING")
                                         .order_by(Strategy.id))]
    assert names == ["RSI 30/70", *[n for n, _ in LIBRARY], *[n for n, _ in SHORT_LIBRARY]]
    for st in s.scalars(select(Strategy).where(Strategy.kind == "INVESTING")):
        StrategyDef.model_validate(st.definition)
    # a deleted library strategy doesn't come back, and a reseed adds nothing
    s.delete(s.scalar(select(Strategy).where(Strategy.name == "Golden cross 50/200")))
    s.commit()
    seed(s, date(2026, 11, 24))
    assert s.scalar(select(Strategy).where(Strategy.name == "Golden cross 50/200")) is None
    assert len(s.scalars(select(Strategy).where(Strategy.kind == "INVESTING")).all()) == len(LIBRARY) + len(SHORT_LIBRARY)


def test_strategy_library_skips_taken_names(s):
    s.add(Strategy(name="20-day breakout", definition={"mine": True}, active=False))
    s.commit()
    seed(s, date(2026, 11, 23))
    mine = s.scalars(select(Strategy).where(Strategy.name == "20-day breakout")).one()
    assert mine.definition == {"mine": True}


def test_short_library_added_once(s):
    names = ["Death cross 50/200", "Breakdown below 20-day low", "RSI 2 overbought fade"]
    seed(s, date(2026, 11, 23))
    seed(s, date(2026, 11, 24))
    for n in names:
        st = s.scalars(select(Strategy).where(Strategy.name == n)).one()
        assert st.definition["direction"] == "SHORT"
    s.delete(s.scalars(select(Strategy).where(Strategy.name == names[0])).one())
    s.commit()
    seed(s, date(2026, 11, 25))
    assert s.scalar(select(Strategy.id).where(Strategy.name == names[0])) is None


def test_day_short_library_added_once(s):
    from invstr.models import SettingKV
    from invstr.seed import DAY_SHORTS_KEY, add_day_short_strategy_library
    names = ["Opening range breakdown", "VWAP rejection"]
    seed(s, date(2026, 11, 23))
    seed(s, date(2026, 11, 24))
    for n in names:
        st = s.scalars(select(Strategy).where(Strategy.name == n)).one()
        assert (st.kind, st.active, st.definition["direction"]) == ("DAY", False, "SHORT")
    s.delete(s.scalars(select(Strategy).where(Strategy.name == names[0])).one())
    s.commit()
    seed(s, date(2026, 11, 25))
    assert s.scalar(select(Strategy.id).where(Strategy.name == names[0])) is None
    # an install that ran the day library before the shorts existed still gets them once
    s.delete(s.get(SettingKV, DAY_SHORTS_KEY))
    s.delete(s.scalars(select(Strategy).where(Strategy.name == names[1])).one())
    s.flush()
    add_day_short_strategy_library(s)
    assert {st.name for st in s.scalars(select(Strategy).where(Strategy.name.in_(names)))} == set(names)
