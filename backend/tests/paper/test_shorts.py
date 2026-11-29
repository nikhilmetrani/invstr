from datetime import date, datetime

import pytest

from invstr.accounts import update_account
from invstr.calendar import TORONTO
from invstr.models import CashEntry, Order, Position, Trade
from invstr.money import D, px
from invstr.paper.cash import balances, deposit, spendable
from invstr.paper.orders import NO_CASH, OrderRequest, fill_orders_for, place_order
from invstr.paper.positions import sell_shares
from tests.paper.helpers import FRI, MON, TUE, bar, fx_for, hold, load_bars, symbol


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


# --- Task 6: placing and filling SHORT and COVER orders ---------------------------------

def _evening(d):
    return datetime.combine(d, datetime.min.time(), tzinfo=TORONTO).replace(hour=18)


def _shorting(s, cash_cad="10000", **changes):
    update_account(s, 1, **({"short_enabled": True, "max_short_pct": None,
                             "commission_per_trade": D("0")} | changes))
    deposit(s, D(cash_cad), FRI, account_id=1)


def _order(s, side, sym, shares, *, on=FRI, **kw):
    req = OrderRequest(side=side, symbol_id=sym.id, shares=D(shares), **kw)
    return place_order(s, req, account_id=1, now=_evening(on))


def _fill(s, d, rate="1.40"):
    return fill_orders_for(s, d, fx_for(d, rate), account_id=1)


def test_short_market_fills_at_open_and_locks_collateral(s):
    _shorting(s)
    sym = symbol(s, "SHOP.TO")
    load_bars(s, sym, [bar(FRI, 150.0), bar(MON, 152.30)])
    _order(s, "SHORT", sym, "40")
    [r] = _fill(s, MON)
    assert r.status == "FILLED"
    pos = s.query(Position).one()
    assert pos.direction == "SHORT" and pos.shares == D("40")
    assert pos.avg_cost == D("152.30") and pos.collateral == D("9138.00")
    assert pos.stop_price == D("167.53")  # default short_stop_pct 10
    assert spendable(s, MON, account_id=1)["CAD"] == D("6954.00")
    assert s.query(Trade).one().side == "SHORT"


def test_short_cut_to_margin(s):
    _shorting(s, cash_cad="2000")
    sym = symbol(s, "SHOP.TO")
    load_bars(s, sym, [bar(FRI, 150.0), bar(MON, 152.30)])
    _order(s, "SHORT", sym, "40")
    [r] = _fill(s, MON)
    assert r.status == "FILLED" and r.shares == D("26")
    assert r.note.startswith("reduced from 40 shares")


def test_limit_short_fills_on_high(s):
    _shorting(s)
    sym = symbol(s, "SHOP.TO")
    other = symbol(s, "RY.TO")
    load_bars(s, sym, [bar(FRI, 150.0), bar(MON, 150.0, high=156.0)])
    load_bars(s, other, [bar(FRI, 150.0), bar(MON, 150.0, high=154.0)])
    _order(s, "SHORT", sym, "10", order_type="LIMIT", limit_price=D("155"))
    _order(s, "SHORT", other, "10", order_type="LIMIT", limit_price=D("155"))
    filled, expired = _fill(s, MON)
    assert filled.status == "FILLED" and filled.price == D("155.00")
    assert expired.status == "EXPIRED"


def test_usd_short_converts_margin_from_cad(s):
    _shorting(s, fx_fee_kind="PCT", fx_fee_value=D("1.5"))
    sym = symbol(s, "NVDA", "USD")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 100.0)])
    _order(s, "SHORT", sym, "10")
    [r] = _fill(s, MON)
    assert r.status == "FILLED"
    assert spendable(s, MON, account_id=1)["USD"] >= 0
    converted = sum((e.amount for e in s.query(CashEntry).filter_by(
        kind="FX_CONVERT", currency="USD")), D(0))
    assert converted > 0
    assert balances(s, account_id=1)["USD"] == D("1000.00") + converted
    assert s.query(CashEntry).filter_by(kind="FX_CHARGE").count() == 1


def test_one_direction_per_stock(s):
    _shorting(s)
    sym = symbol(s, "AAA")
    hold(s, sym, 10, "50")
    with pytest.raises(ValueError, match="Sell your shares first, then short"):
        _order(s, "SHORT", sym, "5")
    other = symbol(s, "BBB")
    load_bars(s, other, [bar(FRI, 50.0), bar(MON, 50.0)])
    _order(s, "SHORT", other, "5")
    with pytest.raises(ValueError, match="Cover first, then buy"):
        _order(s, "BUY", other, "5")  # pending SHORT
    _fill(s, MON)
    with pytest.raises(ValueError, match="Cover first, then buy"):
        _order(s, "BUY", other, "5", on=MON)  # open SHORT


def test_short_refused_when_off(s):
    deposit(s, D("10000"), FRI, account_id=1)
    sym = symbol(s, "AAA")
    with pytest.raises(ValueError, match="shorting is off for this account"):
        _order(s, "SHORT", sym, "5")
    assert s.query(Order).count() == 0


def test_short_cap(s):
    _shorting(s, max_short_pct=D("10"))
    sym = symbol(s, "SHOP.TO")
    load_bars(s, sym, [bar(FRI, 150.0), bar(MON, 152.30)])
    _order(s, "SHORT", sym, "40")
    [r] = _fill(s, MON)
    assert r.status == "FILLED" and r.shares == D("6")
    assert r.note == "reduced from 40 shares: short cap reached"
    assert r.shares * r.price <= D("1000")


def test_zero_margin_short_still_needs_the_commission(s):
    _shorting(s, cash_cad="3", short_margin_pct=D("0"), commission_per_trade=D("5"))
    sym = symbol(s, "SHOP.TO")
    load_bars(s, sym, [bar(FRI, 150.0), bar(MON, 152.30)])
    _order(s, "SHORT", sym, "40")
    [r] = _fill(s, MON)
    assert r.status == "REJECTED" and r.note == NO_CASH
    assert s.query(Position).count() == 0


def test_partial_cover_then_merge_adds_up(s):
    _shorting(s)
    sym = symbol(s, "AAA")
    wed, thu = date(2026, 11, 25), date(2026, 11, 26)
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 100.0), bar(TUE, 90.0),
                       bar(wed, 110.0), bar(thu, 100.0)])
    _order(s, "SHORT", sym, "40")
    _fill(s, MON)
    pos = s.query(Position).one()
    assert pos.collateral == D("6000.00")
    _order(s, "COVER", sym, "10", position_id=pos.id, on=MON)
    _fill(s, TUE)
    assert s.query(Trade).filter_by(side="COVER").one().realized_pnl == D("100.00")
    _order(s, "SHORT", sym, "10", on=TUE)
    _fill(s, wed)
    assert s.query(Position).count() == 1
    assert pos.shares == D("40")
    assert pos.avg_cost == px((30 * D(100) + 10 * D(110)) / 40) == D("102.50")
    assert pos.collateral == D("4500.00") + D("1100.00") + D("550.00") == D("6150.00")
    _order(s, "COVER", sym, "40", position_id=pos.id, on=wed)
    [r] = _fill(s, thu)
    assert r.status == "FILLED"
    covers = s.query(Trade).filter_by(side="COVER").order_by(Trade.id).all()
    assert covers[-1].realized_pnl == D("100.00")
    assert sum((t.realized_pnl for t in covers), D(0)) == D("200.00")
    assert pos.status == "CLOSED"
    assert spendable(s, thu, account_id=1) == balances(s, account_id=1)
