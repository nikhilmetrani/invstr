"""One USD short through its whole life, a daily step at a time: opened by a LIMIT order,
merged with a second short, partly covered, borrow fees (3 nights over a weekend), then a
margin call covered at the next open. Rate 1.40, no commission, no FX fee, no stop."""

from datetime import date, datetime

from sqlalchemy import select

from invstr.accounts import update_account
from invstr.calendar import TORONTO
from invstr.models import CashEntry, Order, Position, Trade
from invstr.money import D
from invstr.paper.borrow import charge_borrow_fees
from invstr.paper.cash import deposit, locked_collateral, spendable
from invstr.paper.margin import margin_calls
from invstr.paper.orders import OrderRequest, fill_orders_for, place_order
from invstr.paper.stops import process_stops
from invstr.paper.valuation import account_value
from tests.paper.helpers import bar, cash_entry, fx_for, load_bars, symbol

MON16, TUE17, WED18, THU19, FRI20 = (date(2026, 11, d) for d in (16, 17, 18, 19, 20))
MON23, TUE24 = date(2026, 11, 23), date(2026, 11, 24)


def _place(s, side, sym, shares, on, **kw):
    req = OrderRequest(side=side, symbol_id=sym.id, shares=D(shares), stop_mode="NONE", **kw)
    return place_order(s, req, account_id=1,
                       now=datetime.combine(on, datetime.min.time(), tzinfo=TORONTO)
                       .replace(hour=18))


def _day(s, d):
    """The daily run's per-account steps for the shorts."""
    fx = fx_for(d)
    filled = fill_orders_for(s, d, fx, account_id=1)
    process_stops(s, d, fx, account_id=1)
    notes = margin_calls(s, d, account_id=1)
    charge_borrow_fees(s, d, account_id=1)
    return filled, notes


def _check(s, d, *, usd_spendable, collateral, total):
    assert spendable(s, d, account_id=1)["USD"] == D(usd_spendable)
    assert locked_collateral(s, account_id=1)["USD"] == D(collateral)
    assert account_value(s, d, fx_for(d), account_id=1).total_cad == D(total)


def _covers(s, pos):
    """Realized P&L of the position's covers, in order."""
    return list(s.scalars(select(Trade.realized_pnl).where(
        Trade.position_id == pos.id, Trade.side == "COVER").order_by(Trade.id)))


def _fees(s):
    return [(e.date, e.amount, e.note) for e in s.scalars(
        select(CashEntry).where(CashEntry.kind == "BORROW_FEE").order_by(CashEntry.id))]


def test_usd_short_life(s):
    update_account(s, 1, short_enabled=True, max_short_pct=None, commission_per_trade=D("0"),
                   fx_fee_kind="PCT", fx_fee_value=D("0"))
    deposit(s, D("10000"), MON16, account_id=1)
    cash_entry(s, "USD", "5000", on=MON16, kind="DEPOSIT")
    nvda = symbol(s, "NVDA", "USD")
    load_bars(s, nvda, [bar(MON16, 100.0), bar(TUE17, 100.0),
                        bar(WED18, 100.0, high=106.0, close=104.0),
                        bar(THU19, 110.0), bar(FRI20, 100.0),
                        bar(MON23, 120.0, close=170.0), bar(TUE24, 165.0)])
    _check(s, MON16, usd_spendable="5000.00", collateral="0.00", total="17000.00")

    # A LIMIT short at 105 fills Wednesday on the high, at max(open 100, 105).
    first = _place(s, "SHORT", nvda, "10", TUE17, order_type="LIMIT", limit_price=D("105"))
    _day(s, TUE17)
    assert first.status == "PENDING"
    [r], _ = _day(s, WED18)
    assert (r.status, r.price) == ("FILLED", D("105.00"))
    pos = s.scalar(select(Position))
    assert (pos.shares, pos.avg_cost, pos.collateral) == (D("10"), D("105.00"), D("1575.00"))
    # USD 5,000 + 1,050 proceeds - 0.09 fee (10 x 104 x 3% / 365) - 1,575 locked
    _check(s, WED18, usd_spendable="4474.91", collateral="1575.00", total="17013.87")

    # A second short merges: 20 shares at 107.50, collateral 1,575 + 1,100 + 550.
    _place(s, "SHORT", nvda, "10", WED18)
    [r], _ = _day(s, THU19)
    assert (r.status, r.price) == ("FILLED", D("110.00"))
    assert s.scalar(select(Position.id).where(Position.id != pos.id)) is None
    assert (pos.shares, pos.avg_cost, pos.collateral) == (D("20"), D("107.50"), D("3225.00"))
    # 6,049.91 + 1,100 - 0.18 fee (20 x 110 x 3% / 365) - 3,225 locked
    _check(s, THU19, usd_spendable="3924.73", collateral="3225.00", total="16929.62")

    # Cover 5 at Friday's open 100: +37.50, collateral released pro rata (15/20).
    cover = _place(s, "COVER", nvda, "5", THU19, position_id=pos.id)
    [r], _ = _day(s, FRI20)
    assert (r.order_id, r.status, r.price) == (cover.id, "FILLED", D("100.00"))
    assert _covers(s, pos) == [D("37.50")]
    assert (pos.shares, pos.collateral, pos.status) == (D("15"), D("2418.75"), "OPEN")
    # Friday's fee is 3 nights: 15 x 100 x 3% / 365 x 3 = 0.37
    assert _fees(s)[-1] == (FRI20, D("-0.37"), "3 nights")
    _check(s, FRI20, usd_spendable="4230.61", collateral="2418.75", total="17209.10")

    # Monday closes at 170: 15 x 170 = 2,550 >= 2,418.75 collateral -> margin call.
    _, notes = _day(s, MON23)
    assert notes == ["margin call: NVDA (Paper account) covers at the next open"]
    [call] = s.scalars(select(Order).where(Order.status == "PENDING")).all()
    assert (call.side, call.trigger, call.shares) == ("COVER", "MARGIN_CALL", D("15"))
    assert _fees(s)[-1] == (MON23, D("-0.21"), "1 night")
    _check(s, MON23, usd_spendable="4230.40", collateral="2418.75", total="15738.81")

    # Covered at Tuesday's open 165: (107.50 - 165) x 15 = -862.50; nothing locked.
    [r], _ = _day(s, TUE24)
    assert (r.order_id, r.status, r.price) == (call.id, "FILLED", D("165.00"))
    assert pos.status == "CLOSED" and pos.collateral == D("0.00")
    _check(s, TUE24, usd_spendable="4174.15", collateral="0.00", total="15843.81")
    assert _covers(s, pos) == [D("37.50"), D("-862.50")]
    assert len(_fees(s)) == 4  # Wed, Thu, Fri (3 nights), Mon; none once covered
