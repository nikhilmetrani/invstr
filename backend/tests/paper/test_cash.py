from datetime import date

import pytest

from invstr.accounts import create_account
from invstr.fees import FxFee, cad_needed_for_usd
from invstr.models import AccountFlow, CashEntry, Order, Position
from invstr.money import D
from invstr.paper.cash import (
    InsufficientCash,
    balances,
    convert,
    deposit,
    fx_charges_total,
    net_deposits_cad,
    reserved,
    spendable,
    withdraw,
)
from tests.paper.helpers import FRI, MON, symbol

d0 = date(2026, 11, 23)
PCT = FxFee("PCT", D("1.5"))


def test_deposit_and_balances(s):
    deposit(s, D("100000"), d0, account_id=1)
    assert balances(s, account_id=1) == {"CAD": D("100000.00"), "USD": D("0.00")}


def test_buy_usd_charges_1_5_percent_in_cad(s):
    deposit(s, D("1000"), d0, account_id=1)
    convert(s, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to",
            rate=D("1.40"), fee=PCT, account_id=1, on=d0)
    assert balances(s, account_id=1) == {"CAD": D("857.90"), "USD": D("100.00")}
    assert fx_charges_total(s, account_id=1) == D("2.10")


def test_sell_usd_charge_taken_from_cad_received(s):
    deposit(s, D("1000"), d0, account_id=1)
    convert(s, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to",
            rate=D("1.40"), fee=PCT, account_id=1, on=d0)
    entries = convert(s, from_ccy="USD", to_ccy="CAD", amount=D("100"), amount_is="from",
                      rate=D("1.40"), fee=PCT, account_id=1, on=d0)
    assert {e.kind for e in entries} == {"FX_CONVERT", "FX_CHARGE"}
    assert balances(s, account_id=1)["USD"] == D("0.00")
    assert balances(s, account_id=1)["CAD"] == D("857.90") + D("140.00") - D("2.10")


def test_sell_usd_with_zero_cad_is_ok(s):
    s.add(CashEntry(account_id=1, date=d0, currency="USD", amount=D("100"), kind="FX_CONVERT"))
    s.flush()
    convert(s, from_ccy="USD", to_ccy="CAD", amount=D("100"), amount_is="from",
            rate=D("1.40"), fee=PCT, account_id=1, on=d0)
    assert balances(s, account_id=1) == {"CAD": D("137.90"), "USD": D("0.00")}


def test_convert_more_than_available_raises_and_writes_nothing(s):
    deposit(s, D("100"), d0, account_id=1)
    with pytest.raises(InsufficientCash):
        convert(s, from_ccy="CAD", to_ccy="USD", amount=D("71"), amount_is="to",
                rate=D("1.40"), fee=PCT, account_id=1, on=d0)
    assert balances(s, account_id=1)["CAD"] == D("100.00")
    assert balances(s, account_id=1)["USD"] == D("0.00")


def test_cad_needed_for_usd():
    assert cad_needed_for_usd(D("100"), D("1.40"), PCT) == D("142.10")


def test_deposit_rejects_non_positive(s):
    with pytest.raises(ValueError):
        deposit(s, D("0"), d0, account_id=1)
    with pytest.raises(ValueError):
        deposit(s, D("-5"), d0, account_id=1)


def test_net_deposits_as_of(s):
    deposit(s, D("100"), date(2026, 11, 23), account_id=1)
    deposit(s, D("50"), date(2026, 12, 1), account_id=1)
    assert net_deposits_cad(s, date(2026, 11, 30), account_id=1) == D("100.00")
    assert net_deposits_cad(s, date(2026, 12, 1), account_id=1) == D("150.00")


def test_balances_are_per_account(s):
    two = create_account(s, "Second").id
    deposit(s, D("100"), d0, account_id=1)
    deposit(s, D("40"), d0, account_id=two)
    assert balances(s, account_id=1)["CAD"] == D("100.00")
    assert balances(s, account_id=two)["CAD"] == D("40.00")


def test_convert_fixed_fee_records_fx_charge(s):
    two = create_account(s, "Second").id
    deposit(s, D("1000"), d0, account_id=1)
    deposit(s, D("1000"), d0, account_id=two)
    convert(s, account_id=1, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to",
            rate=D("1.40"), fee=FxFee("FIXED", D("2.00")), on=d0)
    charges = s.query(CashEntry).filter_by(kind="FX_CHARGE").all()
    assert [(c.account_id, c.currency, c.amount) for c in charges] == [(1, "CAD", D("-2.00"))]
    assert balances(s, account_id=1) == {"CAD": D("858.00"), "USD": D("100.00")}
    assert balances(s, account_id=two) == {"CAD": D("1000.00"), "USD": D("0.00")}
    assert fx_charges_total(s, account_id=two) == D("0.00")


@pytest.mark.parametrize("fee", [FxFee("PCT", D("0")), FxFee("FIXED", D("0"))])
def test_convert_with_zero_fee_writes_no_fx_charge(s, fee):  # Minor 2
    deposit(s, D("1000"), d0, account_id=1)
    entries = convert(s, account_id=1, from_ccy="CAD", to_ccy="USD", amount=D("100"),
                      amount_is="to", rate=D("1.40"), fee=fee, on=d0)
    assert [e.kind for e in entries] == ["FX_CONVERT", "FX_CONVERT"]
    assert s.query(CashEntry).filter_by(kind="FX_CHARGE").count() == 0
    assert balances(s, account_id=1) == {"CAD": D("860.00"), "USD": D("100.00")}


def test_convert_checks_only_its_own_account(s):
    two = create_account(s, "Second").id
    deposit(s, D("1000"), d0, account_id=two)
    with pytest.raises(InsufficientCash):
        convert(s, account_id=1, from_ccy="CAD", to_ccy="USD", amount=D("10"), amount_is="to",
                rate=D("1.40"), fee=PCT, on=d0)


def test_withdraw_records_negative_entry_and_checks_balance(s):
    deposit(s, D("100"), d0, account_id=1)
    e = withdraw(s, "CAD", D("30"), d0, account_id=1)
    assert (e.kind, e.amount) == ("WITHDRAWAL", D("-30.00"))
    assert balances(s, account_id=1)["CAD"] == D("70.00")
    with pytest.raises(InsufficientCash):
        withdraw(s, "USD", D("1"), d0, account_id=1)
    with pytest.raises(ValueError):
        withdraw(s, "CAD", D("0"), d0, account_id=1)


def test_net_deposits_subtract_withdrawals_and_add_flows(s):
    from invstr.models import FxRate

    s.add(FxRate(date=d0, usd_cad=D("1.40"), source="fake"))
    deposit(s, D("1000"), d0, account_id=1)
    withdraw(s, "CAD", D("100"), d0, account_id=1)
    s.add(CashEntry(account_id=1, date=d0, currency="USD", amount=D("50"), kind="FX_CONVERT"))
    s.flush()
    withdraw(s, "USD", D("10"), d0, account_id=1)  # 14.00 CAD at 1.40
    s.add(AccountFlow(account_id=1, date=d0, amount_cad=D("500"), kind="IMPORT"))
    s.flush()
    assert net_deposits_cad(s, d0, account_id=1) == D("1386.00")


def _order(s, sym, order_type, account_id=1, status="PENDING", side="BUY"):
    s.add(Order(account_id=account_id, symbol_id=sym.id, side=side, shares=10,
                order_type=order_type, limit_price=D("50.00") if order_type == "LIMIT" else None,
                fill_on=d0, status=status))
    s.flush()


def test_reserved_counts_pending_limit_buys(s):
    from invstr.accounts import update_account

    update_account(s, 1, commission_per_trade="1.00")
    cad = symbol(s, "RRR", "CAD")
    _order(s, cad, "LIMIT")
    _order(s, cad, "MARKET")
    _order(s, cad, "LIMIT", status="FILLED")
    assert reserved(s, account_id=1) == {"CAD": D("501.00"), "USD": D("0.00")}
    two = create_account(s, "Second").id
    assert reserved(s, account_id=two) == {"CAD": D("0.00"), "USD": D("0.00")}


def test_collateral_is_not_spendable(s):
    deposit(s, D(10000), FRI, account_id=1)
    sym = symbol(s, "SHOP.TO")
    s.add(CashEntry(account_id=1, date=MON, currency="CAD", amount=D("6092.00"), kind="SHORT"))
    s.add(Position(account_id=1, symbol_id=sym.id, shares=D(40), avg_cost=D("152.30"),
                   direction="SHORT", collateral=D("9138.00"), opened_on=MON, status="OPEN"))
    s.flush()
    assert balances(s, account_id=1)["CAD"] == D("16092.00")
    assert spendable(s, MON, account_id=1)["CAD"] == D("6954.00")
    with pytest.raises(InsufficientCash):
        withdraw(s, "CAD", D("7000"), MON, account_id=1)
    with pytest.raises(InsufficientCash):
        convert(s, account_id=1, from_ccy="CAD", to_ccy="USD", amount=D("7000"),
                amount_is="from", rate=D("1.4"), fee=FxFee("PCT", D(0)), on=MON)


def test_limit_short_reserves_margin(s):
    from invstr.accounts import get_account
    sym = symbol(s, "SHOP.TO")
    acct = get_account(s, 1)
    acct.short_margin_pct = D(50)
    acct.commission_per_trade = D(1)
    s.add(Order(account_id=1, symbol_id=sym.id, side="SHORT", order_type="LIMIT",
                limit_price=D(100), shares=D(10), fill_on=MON, status="PENDING"))
    s.flush()
    assert reserved(s, account_id=1)["CAD"] == D("501.00")
