"""Strategy entries and exits in run_minute (spec 3.4, 3.5, 3.6)."""

from datetime import timedelta
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import select

from invstr.accounts import set_account_strategies, update_account
from invstr.day.data import MinuteBar, store_minutes
from invstr.day.engine import MinuteContext, run_minute
from invstr.day.orders import place_bracket, sell_now
from invstr.models import CashEntry, DayEvent, DayOrder, Position, Trade
from invstr.strategies import create_strategy, update_strategy
from tests.day.test_orders import (
    CLOSE,
    MON,
    bought,
    bracket,
    day_account,
    events,
    mb,
    run,
    symbol,
    utc,
)


def _num(v):
    return {"kind": "number", "value": v}


def _close():
    return {"kind": "indicator", "indicator": "close"}


def day_strategy(s, name, *, above=50.0, sell_below=None, bar_minutes=1, entry=("09:35", "15:30"),
                 stop_pct=1.0):
    """Buys while the close is above `above` (stronger the further above); sells below
    `sell_below`."""
    defn = {"markets": ["CA"], "bar_minutes": bar_minutes,
            "entry_from": entry[0], "entry_until": entry[1],
            "buy_all": [{"left": _close(), "op": "above", "right": _num(above)}],
            "sell_any": ([] if sell_below is None else
                         [{"left": _close(), "op": "below", "right": _num(sell_below)}]),
            "stop": {"kind": "PCT", "pct": stop_pct}, "target": {"kind": "R", "r": 2}}
    return create_strategy(s, name=name, definition=defn, kind="DAY")


def auto_account(s, strategies, **settings):
    acc = day_account(s, **settings)
    update_account(s, acc.id, auto_trade=True)
    set_account_strategies(s, acc.id, [st.id for st in strategies])
    return acc


class Feed:
    """Feeds minutes to run_minute: stores each bar and grows the day frames."""

    def __init__(self, s, acc, syms, stocks):
        self.s, self.acc, self.syms = s, acc, syms
        self.rows = {sym.id: [] for sym in syms}
        self.stocks = stocks  # the symbol ids the account's strategies may buy

    def minute(self, hhmm, prices: dict) -> list[DayEvent]:
        bars = {}
        for sym, price in prices.items():
            b = mb(hhmm, price)
            store_minutes(self.s, sym.id, [b], "ibkr")
            self.rows[sym.id].append(b)
            bars[sym.id] = b
        ctx = MinuteContext(
            day_frames={sid: _frame(rows) for sid, rows in self.rows.items() if rows},
            history={}, prev_close={}, stocks={self.acc.id: self.stocks}, close_ts={sym.id: CLOSE for sym in self.syms},
            symbols={sym.id: sym for sym in self.syms})
        return run_minute(self.s, self.acc.id, minute=utc(hhmm), bars=bars,
                          watch=[sym.id for sym in self.syms], context=ctx)

    def until(self, start, end, prices):
        t = utc(start)
        out = []
        while t <= utc(end):
            local = (t - timedelta(hours=5)).strftime("%H:%M")
            out += self.minute(local, prices)
            t += timedelta(minutes=1)
        return out


def _frame(bars: list[MinuteBar]) -> pd.DataFrame:
    idx = pd.DatetimeIndex([b.ts for b in bars], name="ts")
    return pd.DataFrame([(b.open, b.high, b.low, b.close, b.volume, "ibkr") for b in bars],
                        columns=["open", "high", "low", "close", "volume", "source"], index=idx)


def buys(s, acc, **where):
    q = select(DayOrder).where(DayOrder.account_id == acc.id, DayOrder.side == "BUY")
    for k, v in where.items():
        q = q.where(getattr(DayOrder, k) == v)
    return list(s.scalars(q.order_by(DayOrder.id)))


def skips(s, acc):
    return [e.text for e in s.scalars(select(DayEvent).where(
        DayEvent.account_id == acc.id, DayEvent.kind == "SKIP").order_by(DayEvent.id))]


def test_signal_places_a_risk_sized_bracket_that_fills_next_bar(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    [order] = buys(s, acc)
    assert (order.strategy_id, order.status, order.fill_after) == (st.id, "PENDING", utc("10:01"))
    assert order.stop == {"kind": "PCT", "pct": 1.0, "level": None, "price": None,
        "buffer_pct": 0.0}
    assert order.shares == Decimal("62.4686")  # risk sized, capped at 25% with slippage
    feed.minute("10:01", {sym: 100.0})
    assert order.status == "FILLED"
    assert s.get(Trade, order.trade_id).reason == "SIGNAL"


def test_no_auto_trade_no_buys(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st])
    update_account(s, acc.id, auto_trade=False)
    sym = symbol(s, "SHOP")
    Feed(s, acc, [sym], {sym.id}).minute("10:00", {sym: 100.0})
    assert buys(s, acc) == []


def test_only_listed_stocks_are_bought(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st])
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    Feed(s, acc, [shop, ry], {shop.id}).minute("10:00", {shop: 100.0, ry: 100.0})
    assert [o.symbol_id for o in buys(s, acc)] == [shop.id]


def test_a_strategy_buys_only_the_accounts_stocks_in_its_markets(s):
    st = day_strategy(s, "Above 50")  # CA
    acc = auto_account(s, [st])
    shop, aapl = symbol(s, "SHOP"), symbol(s, "AAPL", "USD")
    Feed(s, acc, [shop, aapl], {shop.id, aapl.id}).minute("10:00", {shop: 100.0, aapl: 100.0})
    assert [o.symbol_id for o in buys(s, acc)] == [shop.id]
    assert skips(s, acc) == []


def test_one_buy_per_stock_per_strategy_per_day(s):
    st = day_strategy(s, "Above 50", stop_pct=5)
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    feed.minute("10:01", {sym: 100.0})  # fills
    [order] = buys(s, acc)
    feed.minute("10:02", {sym: 90.0})  # stop hit, signal still true
    assert s.get(Position, order.position_id).status == "CLOSED"
    feed.until("10:03", "10:10", {sym: 100.0})
    assert len(buys(s, acc)) == 1
    assert skips(s, acc) == []


def test_stronger_strategy_first_second_refused_at_max_open(s):
    weak = day_strategy(s, "Above 90", above=90.0)  # 100 is 11% above
    strong = day_strategy(s, "Above 50", above=50.0)  # 100 is 100% above
    acc = auto_account(s, [weak, strong], max_open_positions=1)
    sym = symbol(s, "SHOP")
    Feed(s, acc, [sym], {sym.id}).minute("10:00", {sym: 100.0})
    [order] = buys(s, acc)
    assert order.strategy_id == strong.id
    assert skips(s, acc) == ["Skipped SHOP: 1 open would be exceeded"]


def test_ties_break_by_strategy_then_symbol(s):
    a = day_strategy(s, "A", above=50.0)
    b = day_strategy(s, "B", above=50.0)
    acc = auto_account(s, [b, a], max_open_positions=1)
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    Feed(s, acc, [ry, shop], {shop.id, ry.id}).minute("10:00", {shop: 100.0, ry: 100.0})
    [order] = buys(s, acc)
    assert (order.strategy_id, order.symbol_id) == (min(a.id, b.id), min(shop.id, ry.id))


def test_repeated_skip_is_logged_once(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st], max_open_positions=1)
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    feed = Feed(s, acc, [shop, ry], {shop.id, ry.id})
    feed.until("10:00", "10:05", {shop: 100.0, ry: 99.0})
    assert skips(s, acc) == ["Skipped RY: 1 open would be exceeded"]


def test_five_minute_strategy_ignores_intermediate_minutes(s):
    st = day_strategy(s, "Above 50 (5 min)", bar_minutes=5)
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    for hhmm in ("09:40", "09:41", "09:42", "09:43"):
        feed.minute(hhmm, {sym: 100.0})
        assert buys(s, acc) == []
    feed.minute("09:44", {sym: 100.0})  # completes the 09:40-09:44 bar
    [order] = buys(s, acc)
    assert order.placed_at == utc("09:44")


def test_outside_the_entry_window_no_buy(s):
    st = day_strategy(s, "Late", entry=("11:00", "12:00"))
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:59", {sym: 100.0})
    assert buys(s, acc) == []
    feed.minute("11:00", {sym: 100.0})
    assert len(buys(s, acc)) == 1
    st2 = day_strategy(s, "Early", entry=("09:35", "10:00"))
    acc2 = auto_account(s, [st2], name="Day 2")
    Feed(s, acc2, [sym], {sym.id}).minute("10:01", {sym: 100.0})
    assert buys(s, acc2) == []


def test_sell_rule_sells_only_that_strategys_position(s):
    seller = day_strategy(s, "Sells below 95", sell_below=95.0, stop_pct=10)
    acc = auto_account(s, [seller])
    sym = symbol(s, "SHOP")
    manual = bought(s, acc, sym, at="09:50", fill="09:51", shares="5")  # no strategy
    manual.stop_price = Decimal(50)
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    feed.minute("10:01", {sym: 100.0})
    [order] = buys(s, acc, strategy_id=seller.id)
    pos = s.get(Position, order.position_id)
    feed.minute("10:02", {sym: 94.0})  # sell rule true (stop at 90 not hit)
    [sell] = s.scalars(select(DayOrder).where(DayOrder.side == "SELL")).all()
    assert (sell.position_id, sell.reason) == (pos.id, "RULE")
    feed.minute("10:03", {sym: 94.0})
    assert pos.status == "CLOSED" and manual.status == "OPEN"
    [t] = s.scalars(select(Trade).where(Trade.position_id == pos.id, Trade.side == "SELL"))
    assert t.reason == "RULE"
    assert "Sold SHOP" in events(s, acc)[-1] and "(sell rule)" in events(s, acc)[-1]


def test_paused_strategy_does_not_buy_but_its_stop_still_works(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    feed.minute("10:01", {sym: 100.0})
    [order] = buys(s, acc)
    update_strategy(s, st.id, active=False)
    other = symbol(s, "RY")
    feed2 = Feed(s, acc, [sym, other], {sym.id, other.id})
    feed2.rows[sym.id] = feed.rows[sym.id]
    feed2.minute("10:02", {other: 100.0, sym: 98.0})  # stop at ~99.05 hit
    assert s.get(Position, order.position_id).status == "CLOSED"
    assert len(buys(s, acc)) == 1


def test_daily_loss_by_open_losses_logs_one_limit_event_and_stops_buys(s):
    st = day_strategy(s, "Above 50", stop_pct=10)
    acc = auto_account(s, [st], max_position_pct=Decimal(100))
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    bought(s, acc, shop, shares="200")  # manual, 1% stop at ~99.05
    pos = s.scalars(select(Position).where(Position.account_id == acc.id)).one()
    pos.stop_price = Decimal(50)  # keep it open
    feed = Feed(s, acc, [shop, ry], {ry.id})
    feed.until("10:30", "10:35", {shop: 97.0, ry: 100.0})  # open P&L -610 < -500
    limit = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "LIMIT"))]
    assert limit == ["Daily loss limit reached (C$610 of C$500): no new buys today"]
    assert buys(s, acc, strategy_id=st.id) == []
    assert pos.status == "OPEN"  # no also-sell


def test_daily_loss_also_sell_sells_everything_next_bar(s):
    acc = auto_account(s, [], also_sell_on_loss_limit=True, max_position_pct=Decimal(100))
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    p1 = bought(s, acc, shop, shares="100")
    p2 = bought(s, acc, ry, at="10:02", fill="10:03", shares="100")
    for p in (p1, p2):
        p.stop_price = Decimal(50)
    feed = Feed(s, acc, [shop, ry], set())
    feed.minute("10:30", {shop: 97.0, ry: 97.0})  # -305 each = -610
    sells = list(s.scalars(select(DayOrder).where(DayOrder.side == "SELL")))
    assert sorted(o.position_id for o in sells) == sorted([p1.id, p2.id])
    assert {o.reason for o in sells} == {"LIMIT"}
    [limit] = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "LIMIT"))]
    assert limit.endswith("selling everything")
    feed.minute("10:31", {shop: 97.0, ry: 97.0})
    assert p1.status == p2.status == "CLOSED"
    reasons = set(s.scalars(select(Trade.reason).where(Trade.side == "SELL")))
    assert reasons == {"LIMIT"}
    feed.minute("10:32", {shop: 97.0, ry: 97.0})
    assert len(list(s.scalars(select(DayEvent).where(DayEvent.kind == "LIMIT")))) == 1


def test_no_buy_on_the_last_minute(s):
    st = day_strategy(s, "Above 50", entry=("09:35", "15:59"))
    acc = auto_account(s, [st], no_buys_after="16:00")
    sym = symbol(s, "SHOP")
    Feed(s, acc, [sym], {sym.id}).minute("15:59", {sym: 100.0})
    assert buys(s, acc) == []


def test_sell_now_reason_is_validated(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    with pytest.raises(ValueError):
        sell_now(s, acc.id, pos.id, at=utc("10:10"), reason="STOP")
    order = sell_now(s, acc.id, pos.id, at=utc("10:10"))
    assert order.reason == "MANUAL"
    run(s, acc, sym, mb("10:11", 100.0))
    assert s.get(Trade, order.trade_id).reason == "MANUAL"


def test_no_rate_blocks_buys_with_one_data_event_and_exits_still_run(s):
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st])
    sym = symbol(s, "SHOP")
    manual = bought(s, acc, sym, shares="1")  # a CAD stock, stop ~99.05
    s.add(CashEntry(account_id=acc.id, date=MON, currency="USD", amount=Decimal(25000),
                    kind="DEPOSIT"))  # USD held, no USD/CAD rate stored
    s.flush()
    feed = Feed(s, acc, [sym], {sym.id})
    feed.until("10:00", "10:03", {sym: 100.0})
    data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA"))]
    assert data == ["No USD/CAD rate yet: the daily loss can't be checked, no new buys"]
    assert buys(s, acc, strategy_id=st.id) == []
    feed.minute("10:04", {sym: 98.0})  # the stop still works
    assert manual.status == "CLOSED"


def test_loss_limit_cancels_pending_buys(s):
    acc = auto_account(s, [], max_position_pct=Decimal(100))
    shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
    pos = bought(s, acc, shop, shares="200")
    pos.stop_price = Decimal(50)
    pending = place_bracket(s, acc.id, bracket(ry, shares="1"), at=utc("10:29"))
    assert pending.fill_after == utc("10:30")
    Feed(s, acc, [shop], set()).minute("10:30", {shop: 97.0})  # RY has no bar this minute
    assert (pending.status, pending.note) == ("CANCELLED", "daily loss limit reached")
    assert "Cancelled RY buy 1: daily loss limit reached" in events(s, acc)


def test_usd_account_without_rate_runs_a_minute_without_error(s):
    """Reviewer's repro: an account holding USD with no rate stored used to raise."""
    st = day_strategy(s, "Above 50")
    acc = auto_account(s, [st], usd=25000)
    sym = symbol(s, "SHOP")
    events_ = Feed(s, acc, [sym], {sym.id}).minute("10:00", {sym: 100.0})
    assert [e.kind for e in events_] == ["DATA"]
    assert buys(s, acc) == []
