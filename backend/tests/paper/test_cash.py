from datetime import date

import pytest

from invstr.money import D
from invstr.paper.cash import (
    InsufficientCash,
    balances,
    cad_cost_of_usd,
    convert,
    deposit,
    fx_charges_total,
    net_deposits_cad,
)

d0 = date(2026, 11, 23)


def test_deposit_and_balances(s):
    deposit(s, D("100000"), d0)
    assert balances(s) == {"CAD": D("100000.00"), "USD": D("0.00")}


def test_buy_usd_charges_1_5_percent_in_cad(s):
    deposit(s, D("1000"), d0)
    convert(s, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to",
            rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert balances(s) == {"CAD": D("857.90"), "USD": D("100.00")}
    assert fx_charges_total(s) == D("2.10")


def test_sell_usd_charge_taken_from_cad_received(s):
    deposit(s, D("1000"), d0)
    convert(s, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to",
            rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    entries = convert(s, from_ccy="USD", to_ccy="CAD", amount=D("100"), amount_is="from",
                      rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert {e.kind for e in entries} == {"FX_CONVERT", "FX_CHARGE"}
    assert balances(s)["USD"] == D("0.00")
    assert balances(s)["CAD"] == D("857.90") + D("140.00") - D("2.10")


def test_sell_usd_with_zero_cad_is_ok(s):
    from invstr.models import CashEntry

    s.add(CashEntry(date=d0, currency="USD", amount=D("100"), kind="FX_CONVERT"))
    s.flush()
    convert(s, from_ccy="USD", to_ccy="CAD", amount=D("100"), amount_is="from",
            rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert balances(s) == {"CAD": D("137.90"), "USD": D("0.00")}


def test_convert_more_than_available_raises_and_writes_nothing(s):
    deposit(s, D("100"), d0)
    with pytest.raises(InsufficientCash):
        convert(s, from_ccy="CAD", to_ccy="USD", amount=D("71"), amount_is="to",
                rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert balances(s)["CAD"] == D("100.00")
    assert balances(s)["USD"] == D("0.00")


def test_cad_cost_of_usd():
    assert cad_cost_of_usd(D("100"), D("1.40"), D("1.5")) == D("142.10")


def test_deposit_rejects_non_positive(s):
    with pytest.raises(ValueError):
        deposit(s, D("0"), d0)
    with pytest.raises(ValueError):
        deposit(s, D("-5"), d0)


def test_net_deposits_as_of(s):
    deposit(s, D("100"), date(2026, 11, 23))
    deposit(s, D("50"), date(2026, 12, 1))
    assert net_deposits_cad(s, date(2026, 11, 30)) == D("100.00")
    assert net_deposits_cad(s, date(2026, 12, 1)) == D("150.00")
