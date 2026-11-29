from sqlalchemy import select

from invstr.models import CashEntry
from invstr.money import D, cash
from invstr.paper.borrow import charge, charge_borrow_fees, fee_nights
from invstr.paper.cash import deposit
from tests.paper.helpers import FRI, MON, TUE, bar, load_bars, short, symbol


def test_fee_nights():
    assert fee_nights("CAD", TUE) == 1
    assert fee_nights("CAD", FRI) == 3


def test_borrow_fee_one_night_and_weekend(s):
    sym = symbol(s, "SHT")
    pos = short(s, sym, "10", "100", "1500.00")

    tue = charge(s, pos, on=TUE, price=D("100"), fee_pct=D("3"))
    assert (tue.kind, tue.amount, tue.note) == ("BORROW_FEE", D("-0.08"), "1 night")
    assert tue.position_id == pos.id

    fri = charge(s, pos, on=FRI, price=D("100"), fee_pct=D("3"))
    assert fri.amount == -cash(D("1000") * D(".03") / 365 * 3) == D("-0.25")
    assert fri.note == "3 nights"
    assert fri.position_id == pos.id


def test_borrow_fee_zero_books_nothing(s):
    sym = symbol(s, "SHT")
    pos = short(s, sym, "1", "1", "1.50")
    assert charge(s, pos, on=TUE, price=D("1"), fee_pct=D("3")) is None
    assert s.scalar(select(CashEntry).where(CashEntry.kind == "BORROW_FEE")) is None


def test_charge_borrow_fees_at_the_close(s):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "SHT")
    load_bars(s, sym, [bar(FRI, 90.0, close=100.0), bar(MON, 100.0)])
    short(s, sym, "10", "100", "1500.00")
    short(s, symbol(s, "LATE"), "10", "100", "1500.00", on=MON)  # not opened by FRI, no bars

    charge_borrow_fees(s, FRI, account_id=1)
    [e] = s.scalars(select(CashEntry).where(CashEntry.kind == "BORROW_FEE")).all()
    assert (e.date, e.amount, e.note) == (FRI, D("-0.25"), "3 nights")

    charge_borrow_fees(s, FRI, account_id=1)  # FRI run again (PARTIAL retry): no second fee
    charge_borrow_fees(s, TUE, account_id=1)  # no bar on TUE: nothing
    assert len(s.scalars(select(CashEntry).where(CashEntry.kind == "BORROW_FEE")).all()) == 1


def test_skipped_symbol_pays_no_fee(s):
    sym = symbol(s, "SHT")
    load_bars(s, sym, [bar(FRI, 100.0)])
    short(s, sym, "10", "100", "1500.00")
    charge_borrow_fees(s, FRI, account_id=1, skip_symbols={sym.id})
    assert s.scalar(select(CashEntry).where(CashEntry.kind == "BORROW_FEE")) is None
