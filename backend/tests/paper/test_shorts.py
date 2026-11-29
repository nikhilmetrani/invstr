from invstr.models import CashEntry, Position, Trade
from invstr.money import D
from invstr.paper.cash import balances, deposit, spendable
from invstr.paper.positions import sell_shares
from tests.paper.helpers import FRI, MON, symbol


def open_short(s, sym, shares, price, collateral):
    """An OPEN short as Task 6's fill will leave it: opening trade, SHORT cash, collateral."""
    pos = Position(account_id=1, symbol_id=sym.id, shares=D(shares), avg_cost=D(price),
                   stop_price=None, opened_on=FRI, status="OPEN", direction="SHORT",
                   collateral=D(collateral))
    s.add(pos)
    s.flush()
    tr = Trade(position_id=pos.id, side="SHORT", shares=D(shares), price=D(price),
               currency=sym.currency, fill_date=FRI, reason="short", commission=D("0.00"),
               buy_commission_alloc=D("0.00"), realized_pnl=D("0.00"), fx_rate=D(1))
    s.add(tr)
    s.flush()
    s.add(CashEntry(account_id=1, date=FRI, currency=sym.currency,
                    amount=D(shares) * D(price), kind="SHORT", trade_id=tr.id,
                    position_id=pos.id))
    s.flush()
    return pos


def test_cover_books_pnl_and_releases_collateral(s):
    sym = symbol(s, "AAA")
    deposit(s, D("10000"), FRI, account_id=1)
    pos = open_short(s, sym, "40", "152.30", "9138.00")
    t = sell_shares(s, pos, D("40"), price=D("141.10"), on=MON, reason="cover",
                    commission=D(0), fx_rate=D(1))
    assert t.side == "COVER"
    assert t.realized_pnl == D("448.00")
    assert pos.status == "CLOSED"
    assert balances(s, account_id=1)["CAD"] == D("10448.00")
    assert spendable(s, MON, account_id=1)["CAD"] == D("10448.00")
    e = s.query(CashEntry).filter_by(kind="COVER").one()
    assert e.amount == D("-5644.00") and e.position_id == pos.id


def test_partial_cover_releases_pro_rata(s):
    sym = symbol(s, "AAA")
    deposit(s, D("10000"), FRI, account_id=1)
    pos = open_short(s, sym, "40", "100", "6000.00")
    t = sell_shares(s, pos, D("10"), price=D("90"), on=MON, reason="cover",
                    commission=D(0), fx_rate=D(1))
    assert t.realized_pnl == D("100.00")
    assert pos.status == "OPEN" and pos.shares == D("30")
    assert pos.collateral == D("4500.00")
