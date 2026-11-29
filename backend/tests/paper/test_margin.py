from datetime import datetime

from sqlalchemy import select

from invstr.accounts import get_account, update_account
from invstr.calendar import TORONTO
from invstr.models import Order
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.paper.margin import MARGIN_CALL_NOTE, margin_calls
from invstr.paper.orders import OrderRequest, place_order
from tests.paper.helpers import FRI, MON, TUE, bar, load_bars, short, symbol


def _setup(s, mon_close: float):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "ABNB")
    load_bars(s, sym, [bar(FRI, 100.0), bar(MON, 120.0, close=mon_close)])
    pos = short(s, sym, "10", "100", "1500.00")
    return sym, pos


def _pending(s):
    return s.scalars(select(Order).where(Order.status == "PENDING")).all()


def test_margin_call_at_collateral(s):
    _, pos = _setup(s, 150.0)
    notes = margin_calls(s, MON, account_id=1)
    [o] = _pending(s)
    assert (o.side, o.shares, o.order_type, o.tif, o.trigger, o.position_id, o.fill_on) == (
        "COVER", D("10"), "MARKET", "DAY", "MARGIN_CALL", pos.id, TUE)
    name = get_account(s, 1).name
    assert notes == [MARGIN_CALL_NOTE.format(ticker="ABNB", account=name)]
    assert notes == [f"margin call: ABNB ({name}) covers at the next open"]

    assert margin_calls(s, MON, account_id=1) == []  # a pending cover: no second order
    assert len(_pending(s)) == 1


def test_no_margin_call_below_collateral(s):
    _setup(s, 149.99)
    assert margin_calls(s, MON, account_id=1) == []
    assert _pending(s) == []


def test_margin_call_cancels_other_pending_orders(s):
    update_account(s, 1, short_enabled=True)
    sym, _ = _setup(s, 150.0)
    add = place_order(s, OrderRequest("SHORT", sym.id, D("2"), order_type="LIMIT",
                                      limit_price=D("160"), tif="GTC"),
                      account_id=1, now=datetime(2026, 11, 20, 12, tzinfo=TORONTO))
    margin_calls(s, MON, account_id=1)
    assert add.status == "CANCELLED"
    [o] = _pending(s)
    assert o.trigger == "MARGIN_CALL"


def test_skipped_symbol_gets_no_margin_call(s):
    sym, _ = _setup(s, 150.0)
    assert margin_calls(s, MON, account_id=1, skip_symbols={sym.id}) == []
    assert _pending(s) == []
