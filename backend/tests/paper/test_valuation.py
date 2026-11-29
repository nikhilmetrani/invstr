from datetime import date, timedelta

from sqlalchemy import select

from invstr.accounts import create_account
from invstr.models import AccountFlow, AccountSnapshot, FxRate, Trade
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.paper.positions import sell_shares
from invstr.paper.valuation import account_value, all_accounts_summary, snapshot, twr
from tests.paper.helpers import FRI, MON, TUE, bar, cash_entry, fx_for, hold, load_bars, symbol


def test_twr_ignores_deposits(s):
    deposit(s, D("100000"), FRI, account_id=1)
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    deposit(s, D("10000"), MON, account_id=1)
    snap = snapshot(s, MON, fx_for(MON), account_id=1)
    assert (snap.total_cad, snap.net_deposits_cad) == (D("110000.00"), D("110000.00"))
    assert twr(s, FRI, MON, account_id=1) == 0


def test_twr_gain(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0)])
    hold(s, sym, 1000, "100")
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    snapshot(s, MON, fx_for(MON), account_id=1)
    assert twr(s, FRI, MON, account_id=1) == D("0.10")


def test_twr_chains_and_needs_two_snapshots(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    tue = date(2026, 11, 24)
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0), bar(tue, 99.0)])
    hold(s, sym, 1000, "100")
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    assert twr(s, FRI, FRI, account_id=1) == 0
    snapshot(s, MON, fx_for(MON), account_id=1)
    snapshot(s, tue, fx_for(tue), account_id=1)
    assert twr(s, FRI, tue, account_id=1) == D("-0.01")  # 1.10 * 0.90 - 1


def test_snapshot_upserts(s):
    deposit(s, D("100000"), FRI, account_id=1)
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    deposit(s, D("5"), FRI, account_id=1)
    snapshot(s, FRI, fx_for(FRI, "1.35"), account_id=1)
    [row] = s.scalars(select(AccountSnapshot)).all()
    assert (row.total_cad, row.usd_cad) == (D("100005.00"), D("1.35"))


def test_account_value_mixed_currencies(s):
    deposit(s, D("1000"), FRI, account_id=1)
    cash_entry(s, "USD", "300")
    sym = symbol(s, "UUU", "USD")
    load_bars(s, sym, [bar(FRI, 20.0)])
    hold(s, sym, 10, "20")  # USD 300 - 200 = 100 left

    v = account_value(s, FRI, fx_for(FRI), account_id=1)

    assert (v.cad_cash, v.usd_cash, v.holdings_cad, v.total_cad) == (
        D("1000.00"), D("100.00"), D("280.00"), D("1420.00"))
    assert (v.usd_cad, v.stale_fx) == (D("1.40"), False)

    s.add(FxRate(date=FRI, usd_cad=D("1.40"), source="fake"))
    s.flush()
    v2 = account_value(s, MON, account_id=1)  # rate from the table, last close <= MON
    assert (v2.total_cad, v2.usd_cad, v2.stale_fx) == (D("1420.00"), D("1.40"), True)


def test_account_value_fresh_account_without_fx(s):
    deposit(s, D("100000"), FRI, account_id=1)
    v = account_value(s, FRI, account_id=1)
    assert v.total_cad == D("100000.00")


def test_account_value_is_as_of_date(s):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 60.0)])
    pos = hold(s, sym, 100, "50")  # 100 shares bought Friday
    # Monday: 100 more at 60, recorded as a trade + ledger entry.
    pos.shares = 200
    s.add(Trade(position_id=pos.id, side="BUY", shares=100, price=D("60"), currency="CAD",
                fill_date=MON, reason="MANUAL"))
    cash_entry(s, "CAD", "-6000", on=MON, kind="BUY")

    assert account_value(s, FRI, fx_for(FRI), account_id=1).total_cad == D("100000.00")  # 95000 + 100 * 50
    assert account_value(s, MON, fx_for(MON), account_id=1).total_cad == D("101000.00")  # 89000 + 200 * 60

    pos.status, pos.closed_on = "CLOSED", MON
    cash_entry(s, "CAD", "12000", on=MON, kind="SELL")
    s.flush()
    assert account_value(s, FRI, fx_for(FRI), account_id=1).total_cad == D("100000.00")
    assert account_value(s, MON, fx_for(MON), account_id=1).total_cad == D("101000.00")


def test_stale_fx_against_expected_rate_date(s):  # M6
    deposit(s, D("1000"), FRI, account_id=1)
    s.add(FxRate(date=FRI, usd_cad=D("1.40"), source="fake"))
    s.flush()
    sat = FRI + timedelta(days=1)
    assert account_value(s, sat, fx_fresh_on=FRI, account_id=1).stale_fx is False
    assert account_value(s, MON, fx_fresh_on=MON, account_id=1).stale_fx is True


def test_twr_ignores_import_flow(s):
    deposit(s, D("100000"), FRI, account_id=1)
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    # An imported 10,000 holding arrives on MON, with its offsetting flow.
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 100.0)])
    hold(s, sym, 100, "100", on=MON)
    cash_entry(s, "CAD", "10000", on=MON, kind="ADJUST")  # undo hold()'s cash debit
    s.add(AccountFlow(account_id=1, date=MON, amount_cad=D("10000"), kind="IMPORT"))
    s.flush()
    snap = snapshot(s, MON, fx_for(MON), account_id=1)
    assert (snap.total_cad, snap.net_deposits_cad) == (D("110000.00"), D("110000.00"))
    assert twr(s, FRI, MON, account_id=1) == 0


def test_valuation_is_per_account(s):
    two = create_account(s, "Second").id
    deposit(s, D("1000"), FRI, account_id=1)
    deposit(s, D("50"), FRI, account_id=two)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 10.0)])
    hold(s, sym, 10, "10", account_id=two)
    assert account_value(s, FRI, fx_for(FRI), account_id=1).total_cad == D("1000.00")
    assert account_value(s, FRI, fx_for(FRI), account_id=two).total_cad == D("50.00")
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    snapshot(s, FRI, fx_for(FRI), account_id=two)
    assert len(s.scalars(select(AccountSnapshot)).all()) == 2


def test_all_accounts_summary_totals(s):
    two = create_account(s, "Second", platform="IBKR").id
    tue, wed = date(2026, 11, 24), date(2026, 11, 25)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0), bar(tue, 99.0), bar(wed, 108.9)])
    deposit(s, D("100000"), FRI, account_id=1)
    deposit(s, D("1000"), FRI, account_id=two)
    hold(s, sym, 1000, "100", on=FRI)  # account 1: 1000 x close
    for day in (FRI, MON, tue):
        snapshot(s, day, fx_for(day), account_id=1)
        snapshot(s, day, fx_for(day), account_id=two)
    rows = all_accounts_summary(s, wed)  # wed is not snapshotted: built live
    assert [r["account_id"] for r in rows] == [1, two, None]
    assert rows[1]["platform"] == "IBKR"
    assert [r["total_cad"] for r in rows] == [D("108900.00"), D("1000.00"), D("109900.00")]
    # Account 1 is 100000 -> 110000 -> 99000 -> 108900: 1.1 * 0.9 * 1.1 - 1 = 8.9%
    # (the one-day change would be +10%).
    assert rows[0]["change_pct"] == D("8.9")
    assert rows[1]["change_pct"] == D("0")
    # Total chains the summed series: 101000, 111000, 100000, 109900.
    expected = (D("111000") / D("101000") * D("100000") / D("111000")
                * D("109900") / D("100000") - 1) * 100
    assert rows[2]["change_pct"] == expected
    assert rows[2]["change_pct"] != (D("109900") / D("100000") - 1) * 100


def test_all_accounts_summary_without_money_in_has_no_change(s):
    rows = all_accounts_summary(s, FRI)
    assert [(r["account_id"], r["change_pct"]) for r in rows] == [(1, None), (None, None)]


def test_since_start_counts_from_the_deposits_not_the_first_snapshot(s):
    """A day account trades before its first snapshot (or has none yet): the return starts
    from the money put in, as the since-start dollar figure does."""
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 110.0)])
    deposit(s, D("1000"), FRI, account_id=1)
    hold(s, sym, 5, "100", on=FRI)  # 500 cash + 5 x close
    # no snapshot at all: 500 + 550 on Monday = +5% on the 1000 put in
    assert all_accounts_summary(s, MON)[0]["change_pct"] == D("5")
    # the first snapshot comes after the gain: still counted from the deposit
    snapshot(s, MON, fx_for(MON), account_id=1)
    assert all_accounts_summary(s, MON)[0]["change_pct"] == D("5")


def test_exposure_null_stop_uses_notional(s):
    from invstr.paper.positions import exposure_for_symbol

    sym = symbol(s, "AAA", "CAD")
    pos = hold(s, sym, 100, "50")
    pos.stop_price = None
    s.flush()
    planned, exposure = exposure_for_symbol(s, sym.id, D("50"), D("1"), account_id=1,
                                            stop_pct=D("10"))
    assert (planned, exposure) == (D("500"), D("5000"))
    two = create_account(s, "Second").id
    assert exposure_for_symbol(s, sym.id, D("50"), D("1"), account_id=two,
                               stop_pct=D("10")) == (0, 0)


def test_past_value_counts_shares_sold_later(s):
    deposit(s, D("10000"), FRI, account_id=1)
    sym = symbol(s, "AAA", "CAD")
    load_bars(s, sym, [bar(FRI, 50.0), bar(MON, 50.0), bar(TUE, 50.0)])
    pos = hold(s, sym, 100, "50")  # 5000 cash + 5000 held, flat prices
    sell_shares(s, pos, 40, price=D("50"), on=MON, reason="MANUAL", commission=D(0),
                fx_rate=D(1))
    sell_shares(s, pos, 60, price=D("50"), on=TUE, reason="MANUAL", commission=D(0),
                fx_rate=D(1))
    for d in (FRI, MON, TUE):
        assert account_value(s, d, fx_for(d), account_id=1).total_cad == D("10000.00")
    assert account_value(s, FRI, fx_for(FRI), account_id=1).holdings_cad == D("5000.00")
    assert account_value(s, MON, fx_for(MON), account_id=1).holdings_cad == D("3000.00")
    assert account_value(s, TUE, fx_for(TUE), account_id=1).holdings_cad == D("0.00")


def test_value_counts_short_as_owed(s):
    from invstr.models import CashEntry, Position, Trade
    deposit(s, D("10000"), FRI, account_id=1)
    sym = symbol(s, "MON", "CAD")
    load_bars(s, sym, [bar(FRI, 152.30), bar(MON, 141.10)])
    s.add(CashEntry(account_id=1, date=MON, currency="CAD", amount=D("6092.00"), kind="SHORT"))
    pos = Position(account_id=1, symbol_id=sym.id, direction="SHORT", shares=40, avg_cost=D("152.30"),
                   collateral=D("9138.00"), opened_on=MON, status="OPEN")
    s.add(pos)
    s.flush()
    s.add(Trade(position_id=pos.id, side="SHORT", shares=40, price=D("152.30"),
                currency="CAD", fill_date=MON, reason="MANUAL"))
    s.flush()
    v = account_value(s, MON, fx_for(MON), account_id=1)
    assert (v.total_cad, v.short_cad, v.collateral_cad) == (D("10448.00"), D("-5644.00"), D("9138.00"))
    assert v.holdings_cad == D("-5644.00")
    assert account_value(s, FRI, fx_for(FRI), account_id=1).total_cad == D("10000.00")


def test_long_value_rounds_once_like_before_shorts(s):
    """Longs are summed unrounded and rounded once (per-position rounding would drift a cent)."""
    deposit(s, D("1000"), FRI, account_id=1)
    cash_entry(s, "USD", "100")
    usd = symbol(s, "UUU", "USD")
    a, b = symbol(s, "AAA", "CAD"), symbol(s, "BBB", "CAD")
    load_bars(s, usd, [bar(FRI, 10.01)])
    load_bars(s, a, [bar(FRI, 0.01)])
    load_bars(s, b, [bar(FRI, 0.01)])
    hold(s, usd, D("0.3333"), "10.01")
    hold(s, a, D("0.5"), "0.01")
    hold(s, b, D("0.5"), "0.01")
    v = account_value(s, FRI, fx_for(FRI), account_id=1)
    # 0.3333 x 10.01 x 1.40 + 2 x 0.5 x 0.01 = 4.6808662 -> 4.68 (per-position: 4.70)
    assert v.holdings_cad == D("4.68")
