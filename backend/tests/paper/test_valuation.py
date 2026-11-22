from datetime import date, timedelta

from sqlalchemy import select

from invstr.models import AccountSnapshot, FxRate, Trade
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.paper.valuation import account_value, snapshot, twr
from tests.paper.helpers import FRI, MON, bar, cash_entry, fx_for, hold, load_bars, symbol


def test_twr_ignores_deposits(s):
    deposit(s, D("100000"), FRI)
    snapshot(s, FRI, fx_for(FRI))
    deposit(s, D("10000"), MON)
    snap = snapshot(s, MON, fx_for(MON))
    assert (snap.total_cad, snap.net_deposits_cad) == (D("110000.00"), D("110000.00"))
    assert twr(s, FRI, MON) == 0


def test_twr_gain(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0)])
    hold(s, sym, 1000, "100")
    snapshot(s, FRI, fx_for(FRI))
    snapshot(s, MON, fx_for(MON))
    assert twr(s, FRI, MON) == D("0.10")


def test_twr_chains_and_needs_two_snapshots(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    tue = date(2026, 11, 24)
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0), bar(tue, 99.0)])
    hold(s, sym, 1000, "100")
    snapshot(s, FRI, fx_for(FRI))
    assert twr(s, FRI, FRI) == 0
    snapshot(s, MON, fx_for(MON))
    snapshot(s, tue, fx_for(tue))
    assert twr(s, FRI, tue) == D("-0.01")  # 1.10 * 0.90 - 1


def test_snapshot_upserts(s):
    deposit(s, D("100000"), FRI)
    snapshot(s, FRI, fx_for(FRI))
    deposit(s, D("5"), FRI)
    snapshot(s, FRI, fx_for(FRI, "1.35"))
    [row] = s.scalars(select(AccountSnapshot)).all()
    assert (row.total_cad, row.usd_cad) == (D("100005.00"), D("1.35"))


def test_account_value_mixed_currencies(s):
    deposit(s, D("1000"), FRI)
    cash_entry(s, "USD", "300")
    sym = symbol(s, "UUU", "USD")
    load_bars(s, sym, [bar(FRI, 20.0)])
    hold(s, sym, 10, "20")  # USD 300 - 200 = 100 left

    v = account_value(s, FRI, fx_for(FRI))

    assert (v.cad_cash, v.usd_cash, v.holdings_cad, v.total_cad) == (
        D("1000.00"), D("100.00"), D("280.00"), D("1420.00"))
    assert (v.usd_cad, v.stale_fx) == (D("1.40"), False)

    s.add(FxRate(date=FRI, usd_cad=D("1.40"), source="fake"))
    s.flush()
    v2 = account_value(s, MON)  # rate from the table, last close <= MON
    assert (v2.total_cad, v2.usd_cad, v2.stale_fx) == (D("1420.00"), D("1.40"), True)


def test_account_value_fresh_account_without_fx(s):
    deposit(s, D("100000"), FRI)
    v = account_value(s, FRI)
    assert v.total_cad == D("100000.00")


def test_account_value_is_as_of_date(s):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 60.0)])
    pos = hold(s, sym, 100, "50")  # 100 shares bought Friday
    # Monday: 100 more at 60, recorded as a trade + ledger entry.
    pos.shares = 200
    s.add(Trade(position_id=pos.id, side="BUY", shares=100, price=D("60"), currency="CAD",
                fill_date=MON, reason="MANUAL"))
    cash_entry(s, "CAD", "-6000", on=MON, kind="BUY")

    assert account_value(s, FRI, fx_for(FRI)).total_cad == D("100000.00")  # 95000 + 100 * 50
    assert account_value(s, MON, fx_for(MON)).total_cad == D("101000.00")  # 89000 + 200 * 60

    pos.status, pos.closed_on = "CLOSED", MON
    cash_entry(s, "CAD", "12000", on=MON, kind="SELL")
    s.flush()
    assert account_value(s, FRI, fx_for(FRI)).total_cad == D("100000.00")
    assert account_value(s, MON, fx_for(MON)).total_cad == D("101000.00")


def test_stale_fx_against_expected_rate_date(s):  # M6
    deposit(s, D("1000"), FRI)
    s.add(FxRate(date=FRI, usd_cad=D("1.40"), source="fake"))
    s.flush()
    sat = FRI + timedelta(days=1)
    assert account_value(s, sat, fx_fresh_on=FRI).stale_fx is False
    assert account_value(s, MON, fx_fresh_on=MON).stale_fx is True
