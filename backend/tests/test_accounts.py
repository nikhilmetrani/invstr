from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import (
    account_settings,
    account_strategy_ids,
    create_account,
    get_account,
    list_accounts,
    set_account_strategies,
    update_account,
)
from invstr.models import Account, CashEntry, Strategy
from invstr.seed import RSI_STRATEGY_NAME, seed


@pytest.fixture
def seeded(s):
    seed(s, date(2026, 11, 20))
    return s


def test_seed_creates_account_1(seeded):
    acc = get_account(seeded, 1)
    assert acc.name == "Paper account" and acc.platform == ""
    assert acc.risk_pct == Decimal("1.0") and acc.fx_fee_value == Decimal("1.5")
    dep = seeded.scalar(select(CashEntry).where(CashEntry.kind == "DEPOSIT"))
    assert dep.account_id == 1 and dep.amount == Decimal("100000.00")
    assert len(account_strategy_ids(seeded, 1)) == 1
    seed(seeded, date(2026, 11, 20))  # idempotent
    assert len(list_accounts(seeded)) == 1


def test_get_account_missing(s):
    with pytest.raises(LookupError):
        get_account(s, 99)


def test_create_account_copies_settings_and_assigns_rsi(seeded):
    update_account(seeded, 1, risk_pct="2.5", fx_fee_kind="FIXED", fx_fee_value="9.95")
    new = create_account(seeded, "Second", platform="Questrade")
    st = account_settings(seeded, new.id)
    assert st.risk_pct == Decimal("2.5") and st.fx_fee_kind == "FIXED"
    assert st.fx_fee_value == Decimal("9.95")
    assert new.platform == "Questrade" and new.id != 1
    rsi = seeded.scalar(select(Strategy).where(Strategy.name == RSI_STRATEGY_NAME))
    assert account_strategy_ids(seeded, new.id) == {rsi.id}


def test_create_account_deposits_starting_cash(seeded):
    new = create_account(seeded, "Second", starting_cash_cad=Decimal(5000), on=date(2026, 11, 21))
    dep = seeded.scalar(select(CashEntry).where(CashEntry.account_id == new.id))
    assert dep.kind == "DEPOSIT" and dep.currency == "CAD"
    assert dep.amount == Decimal("5000.00") and dep.date == date(2026, 11, 21)


@pytest.mark.parametrize("changes", [
    {"risk_pct": 0}, {"risk_pct": 101}, {"concentration_pct": 0}, {"concentration_pct": 100.5},
    {"stop_pct": 0}, {"stop_pct": 100}, {"commission_per_trade": -1},
    {"fx_fee_kind": "BAD"}, {"fx_fee_value": -1}, {"fx_fee_value": 100},
    {"fx_fee_kind": "FIXED", "fx_fee_value": -0.5}, {"name": ""}, {"name": "  "},
    {"risk_pct": "abc"}, {"bogus": 1},
])
def test_update_account_validates(seeded, changes):
    with pytest.raises(ValueError):
        update_account(seeded, 1, **changes)


def test_update_account_accepts_edges(seeded):
    update_account(seeded, 1, risk_pct=100, concentration_pct=100, stop_pct="99.9",
                   commission_per_trade=0, fx_fee_kind="FIXED", fx_fee_value=250, name="Renamed")
    acc = get_account(seeded, 1)
    assert acc.name == "Renamed" and acc.fx_fee_value == Decimal(250)


def test_duplicate_name_rejected(seeded):
    create_account(seeded, "Second")
    with pytest.raises(ValueError):
        create_account(seeded, "Second")
    with pytest.raises(ValueError):
        update_account(seeded, 1, name="Second")
    assert [a.name for a in list_accounts(seeded)] == ["Paper account", "Second"]


def test_set_account_strategies_replaces(seeded):
    other = Strategy(name="Other", definition={}, active=True)
    seeded.add(other)
    seeded.flush()
    set_account_strategies(seeded, 1, [other.id])
    assert account_strategy_ids(seeded, 1) == {other.id}
    set_account_strategies(seeded, 1, [])
    assert account_strategy_ids(seeded, 1) == set()
    assert seeded.get(Account, 1) is not None
