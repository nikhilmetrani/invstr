"""Day short brackets: specs, stop and target maths, and placing a short."""

from datetime import datetime
from decimal import Decimal as D

import pandas as pd
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from invstr.accounts import day_settings, update_account
from invstr.calendar import TORONTO
from invstr.day.engine import close_session
from invstr.day.library import DAY_LIBRARY, DAY_SHORT_LIBRARY
from invstr.day.live import live_state
from invstr.day.orders import (
    EXIT_REASONS,
    buy_fill_price,
    place_bracket,
    sell_now,
    short_fill_price,
    stop_from_spec,
    target_from_spec,
)
from invstr.day.rules import DayStrategyDef, StopSpec, TargetSpec
from invstr.models import CashEntry, DayOrder, DayScan, Position, Trade
from invstr.money import cash, px
from invstr.strategies import create_strategy
from tests.day.test_entries import Feed, auto_account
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


def test_short_target_by_r():
    assert target_from_spec({"kind": "R", "r": 2}, D("142.18"), D("143.60"), "SHORT") == D("139.34")


def test_short_target_pct_and_price():
    assert target_from_spec({"kind": "PCT", "pct": 2}, D(100), D(101), "SHORT") == px("98")
    assert target_from_spec({"kind": "PRICE", "price": 99}, D(100), D(101), "SHORT") == px("99")
    assert target_from_spec({"kind": "PRICE", "price": 101}, D(100), D(102), "SHORT") is None


def _levels(or_high: float, or_low: float) -> pd.DataFrame:
    """Six 1-minute bars from the open whose first five set the opening range."""
    idx = pd.date_range("2026-11-23 14:30", periods=6, freq="1min")
    return pd.DataFrame({"open": [142.0] * 6, "high": [or_high] + [142.5] * 5,
                         "low": [or_low] + [141.5] * 5, "close": [142.0] * 6,
                         "volume": [1000] * 6}, index=idx)


def test_short_stop_level_must_be_above():
    df = _levels(143.60, 141.0)
    spec = {"kind": "LEVEL", "level": "or_high", "or_minutes": 5}
    assert stop_from_spec(spec, D("142.18"), df, "SHORT") == px("143.60")
    buffered = {**spec, "buffer_pct": 0.5}
    assert stop_from_spec(buffered, D("142.18"), df, "SHORT") == px(D("143.60") * D("1.005"))
    low = {"kind": "LEVEL", "level": "or_low", "or_minutes": 5}
    assert stop_from_spec(low, D("142.18"), df, "SHORT") is None


def test_short_stop_pct_and_price():
    assert stop_from_spec({"kind": "PCT", "pct": 1}, D(100), None, "SHORT") == px("101")
    assert stop_from_spec({"kind": "PRICE", "price": 101}, D(100), None, "SHORT") == px("101")
    assert stop_from_spec({"kind": "PRICE", "price": 99}, D(100), None, "SHORT") is None


def test_short_fill_price_takes_off_slippage():
    assert short_fill_price(D(100), D("0.05")) == px("99.95")


def _def(direction, stop, target):
    return {"markets": ["US"], "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                           "op": "below",
                                           "right": {"kind": "indicator", "indicator": "vwap"}}],
            "stop": stop, "target": target, "direction": direction}


def test_day_short_def_rejects_long_levels():
    with pytest.raises(ValidationError, match="a short's stop must be above the entry"):
        DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "or_low"},
                                           {"kind": "R", "r": 2}))
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "or_high"},
                                           {"kind": "LEVEL", "level": "day_high"}))
    with pytest.raises(ValidationError):  # a long keeps its sets
        DayStrategyDef.model_validate(_def("LONG", {"kind": "LEVEL", "level": "day_high"},
                                           {"kind": "R", "r": 2}))
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(_def("LONG", {"kind": "PCT", "pct": 1},
                                           {"kind": "LEVEL", "level": "day_low"}))
    ok = DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "day_high"},
                                            {"kind": "LEVEL", "level": "or_low"}))
    assert ok.direction == "SHORT"


def test_short_library_validates():
    names = [n for n, _ in DAY_SHORT_LIBRARY]
    assert names == ["Opening range breakdown", "VWAP rejection"]
    for _, definition in DAY_SHORT_LIBRARY:
        assert DayStrategyDef.model_validate(definition).direction == "SHORT"
    assert not {n for n, _ in DAY_LIBRARY} & set(names)


def short_account(s, **kw):
    acc = day_account(s, **kw)
    update_account(s, acc.id, short_enabled=True)
    return acc


def short(sym, **kw):
    return bracket(sym, stop=kw.pop("stop", StopSpec(kind="PCT", pct=1)), side="SHORT", **kw)


def test_place_short_bracket_refused_when_off(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    with pytest.raises(ValueError, match="shorting is off for this account"):
        place_bracket(s, acc.id, short(sym), at=utc("10:00"))


def test_place_short_bracket_refused_with_long_held(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    bought(s, acc, sym)
    with pytest.raises(ValueError, match="Sell your shares first, then short"):
        place_bracket(s, acc.id, short(sym), at=utc("10:05"))


def test_short_refused_beside_pending_buy_and_buy_beside_pending_short(s):
    acc = short_account(s)
    sym, other = symbol(s, "SHOP"), symbol(s, "RY")
    place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    with pytest.raises(ValueError, match="Sell your shares first, then short"):
        place_bracket(s, acc.id, short(sym), at=utc("10:00"))
    place_bracket(s, acc.id, short(other), at=utc("10:00"))
    with pytest.raises(ValueError, match="Cover first, then buy"):
        place_bracket(s, acc.id, bracket(other), at=utc("10:00"))


def test_place_short_bracket(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym), at=utc("10:00"))
    assert (order.side, order.status, order.shares) == ("SHORT", "PENDING", D(10))


def test_short_counts_toward_trades_and_open_limits(s):
    acc = short_account(s, max_trades_per_day=1)
    a, b = symbol(s, "SHOP"), symbol(s, "RY")
    place_bracket(s, acc.id, short(a), at=utc("10:00"))
    with pytest.raises(ValueError, match="max 1 trades a day reached"):
        place_bracket(s, acc.id, bracket(b), at=utc("10:00"))


def test_short_blocked_after_no_buys_after(s):
    acc = short_account(s, no_buys_after="15:00")
    sym = symbol(s, "SHOP")
    with pytest.raises(ValueError, match="no new buys after 15:00"):
        place_bracket(s, acc.id, short(sym), at=utc("15:01"))


def test_short_cash_check_uses_margin(s):
    # About C$5,000 cash left after a C$20,000 buy: an 80-share short at ~100 (C$8,000) locks
    # only its 50 % margin (~C$4,000), where a buy of the same would need C$8,000.
    acc = short_account(s, max_position_pct=100)
    sym, other = symbol(s, "SHOP"), symbol(s, "RY")
    bought(s, acc, other, shares="200")
    with pytest.raises(ValueError, match="not enough cash"):
        place_bracket(s, acc.id, bracket(sym, shares="80"), at=utc("10:05"))
    order = place_bracket(s, acc.id, short(sym, shares="80"), at=utc("10:05"))
    assert order.side == "SHORT"


def test_risk_sized_short_respects_short_cap(s):
    acc = short_account(s, max_position_pct=100)
    update_account(s, acc.id, max_short_pct=D(4))  # C$1,000 of C$25,000
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym, shares=None), at=utc("10:00"))
    assert order.shares == D(10)  # C$1,000 of room at 100; the risk alone would allow 250


def test_exit_reasons_and_sell_now_covers_a_short(s):
    assert EXIT_REASONS == ("MANUAL", "RULE", "LIMIT", "MARGIN_CALL")
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = Position(account_id=acc.id, symbol_id=sym.id, shares=D(10), avg_cost=px("100"),
                   opened_on=utc("10:00").date(), status="OPEN", source="APP", direction="SHORT",
                   collateral=D("1500.00"))
    s.add(pos)
    s.flush()
    order = sell_now(s, acc.id, pos.id, at=utc("10:10"), reason="MARGIN_CALL")
    assert (order.side, order.reason, order.shares) == ("COVER", "MARGIN_CALL", D(10))
    with pytest.raises(ValueError, match="already has a pending"):
        sell_now(s, acc.id, pos.id, at=utc("10:11"))
    assert s.scalars(select(DayOrder).where(DayOrder.position_id == pos.id)).one() is order


# --- the engine: fills, exits, flatten, fees, margin calls --------------------------------


def shorted(s, acc, sym, at="10:00", fill="10:01", open_=100.0, **kw):
    """Place a short bracket at `at` and fill it on the `fill` bar; returns the position."""
    order = place_bracket(s, acc.id, short(sym, **kw), at=utc(at))
    run(s, acc, sym, mb(fill, open_, h=open_ + 0.1, lo=open_ - 0.1))
    assert order.status == "FILLED", order.note
    return s.get(Position, order.position_id)


def covers(s, pos):
    return list(s.scalars(select(Trade).where(Trade.position_id == pos.id,
                                              Trade.side == "COVER")))


def borrow_fees(s, acc):
    return list(s.scalars(select(CashEntry).where(CashEntry.account_id == acc.id,
                                                  CashEntry.kind == "BORROW_FEE")))


def test_day_short_fills_with_collateral(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym)
    fill = short_fill_price(D(100), D("0.05"))  # 99.95
    assert (pos.direction, pos.shares, pos.avg_cost) == ("SHORT", D(10), fill)
    assert pos.stop_price == px(fill * D("1.01"))
    assert pos.target_price == px(fill + 2 * (fill - pos.stop_price))
    assert pos.collateral == D("999.50") + D("499.75")
    [t] = s.scalars(select(Trade).where(Trade.position_id == pos.id)).all()
    assert (t.side, t.reason, t.price) == ("SHORT", "MANUAL", fill)
    assert events(s, acc)[-1] == "Shorted SHOP 10 @ 99.95, stop 100.9495, target 97.951"


def test_day_pending_short_refused_at_fill_after_shorting_turned_off(s):
    acc = short_account(s)
    sym, other = symbol(s, "SHOP"), symbol(s, "RY")
    pos = shorted(s, acc, other)
    order = place_bracket(s, acc.id, short(sym), at=utc("10:02"))
    update_account(s, acc.id, short_enabled=False)
    run(s, acc, sym, mb("10:03", 100.0))
    assert (order.status, order.note) == ("REFUSED", "shorting is off for this account")
    assert s.scalars(select(Position).where(Position.symbol_id == sym.id)).all() == []
    cover = sell_now(s, acc.id, pos.id, at=utc("10:03"))
    run(s, acc, other, mb("10:04", 100.0))
    assert cover.status == "FILLED" and pos.status == "CLOSED"  # covers keep working


def test_live_cash_leaves_out_the_shorts_collateral(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym)
    total = sum((e.amount for e in s.scalars(select(CashEntry).where(
        CashEntry.account_id == acc.id, CashEntry.currency == "CAD"))), D(0))
    state = live_state(s, acc.id, now=datetime(2026, 11, 23, 10, 5, tzinfo=TORONTO))
    assert D(state["cash"]["CAD"]) == total - pos.collateral
    assert D(state["cash"]["CAD"]) == D(25000) - D("499.75")  # the margin, not the proceeds


def test_day_short_limit_fills_on_high(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym, order_type="LIMIT", limit="101"),
                          at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0, h=100.8, lo=99.5))
    assert order.status == "PENDING"
    run(s, acc, sym, mb("10:02", 100.5, h=101.3, lo=100.2))
    assert order.status == "FILLED"
    assert s.get(Trade, order.trade_id).price == short_fill_price(D(101), D("0.05"))


def test_day_short_cut_to_short_cap_at_fill(s):
    acc = short_account(s, max_position_pct=100)
    update_account(s, acc.id, max_short_pct=D(2))  # C$500 of C$25,000
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym, shares="10"), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert order.status == "FILLED" and order.note == "reduced from 10 shares: short cap reached"
    assert s.get(Position, order.position_id).shares == D(5)


def test_day_short_stop_hits_on_high(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym, stop=StopSpec(kind="PRICE", price=101))
    assert pos.stop_price == px("101")
    run(s, acc, sym, mb("10:02", 100.5, h=101.2, lo=100.3))
    [t] = covers(s, pos)
    assert (t.reason, t.price) == ("STOP", buy_fill_price(D(101), D("0.05")))
    assert pos.status == "CLOSED" and pos.collateral == 0
    assert events(s, acc)[-1] == "SHOP stop hit, covered 10 @ 101.0505"


def test_day_short_target_on_low(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym, stop=StopSpec(kind="PRICE", price=101))
    target = px("97.85")  # 99.95 - 2 x 1.05
    assert pos.target_price == target
    run(s, acc, sym, mb("10:02", 99.0, h=99.2, lo=97.5))
    [t] = covers(s, pos)
    assert (t.reason, t.price) == ("TARGET", buy_fill_price(target, D("0.05")))
    assert t.realized_pnl > 0
    assert events(s, acc)[-1] == "SHOP target hit, covered 10 @ 97.8989"


def test_day_short_flattened_at_close_pays_no_fee(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym)
    sell_now(s, acc.id, pos.id, at=utc("15:59"))  # cancelled when the close covers it
    run(s, acc, sym, mb("15:59", 100.0, c=100.2))
    [t] = covers(s, pos)
    assert (t.reason, t.price) == ("CLOSE", buy_fill_price(D("100.2"), D("0.05")))
    assert pos.status == "CLOSED"
    assert borrow_fees(s, acc) == []
    assert "SHOP covered at the close, 10 @ 100.2501" in events(s, acc)
    assert events(s, acc)[-1] == "Cancelled SHOP cover 10: position covered at the close"


def test_day_short_held_overnight_pays_fee(s, monkeypatch):
    from invstr.engine.daily_run import RUN_LOCK
    from invstr.paper import borrow

    acc = short_account(s, sell_at_close=False)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym)
    held = []
    real = borrow.charge

    def charge(*a, **kw):
        held.append(RUN_LOCK.locked())
        return real(*a, **kw)

    monkeypatch.setattr(borrow, "charge", charge)
    run(s, acc, sym, mb("15:59", 100.0, c=100.5))
    close_session(s, acc.id, sym.id, close_ts=CLOSE, last_bar=None,
                  settings=day_settings(s, acc.id))  # the sweep after the close: no second fee
    assert pos.status == "OPEN" and covers(s, pos) == []
    [fee] = borrow_fees(s, acc)
    assert (fee.amount, fee.date, fee.position_id) == (-cash(D(1005) * 3 / 100 / 365), MON,
                                                       pos.id)
    assert held == [False]


def test_day_margin_call_places_cover(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym, open_=100.05, stop=StopSpec(kind="PRICE", price=200),
                  target=TargetSpec(kind="NONE"))
    assert pos.collateral == D("1500.00")
    run(s, acc, sym, mb("10:02", 150.0))
    [order] = s.scalars(select(DayOrder).where(DayOrder.position_id == pos.id,
                                               DayOrder.status == "PENDING")).all()
    assert (order.side, order.reason, order.fill_after) == ("COVER", "MARGIN_CALL",
                                                            utc("10:03"))
    assert events(s, acc)[-1] == "Margin call: SHOP covers at the next minute"
    run(s, acc, sym, mb("10:02", 150.0))  # no second cover
    assert len(s.scalars(select(DayOrder).where(DayOrder.position_id == pos.id,
                                                DayOrder.side == "COVER")).all()) == 1
    run(s, acc, sym, mb("10:03", 150.0))
    [t] = covers(s, pos)
    assert (t.reason, t.price) == ("MARGIN_CALL", buy_fill_price(D(150), D("0.05")))
    assert "Covered SHOP 10 @ 150.075 (margin call)" in events(s, acc)


def test_day_no_margin_call_below_collateral(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = shorted(s, acc, sym, open_=100.05, stop=StopSpec(kind="PRICE", price=200),
                  target=TargetSpec(kind="NONE"))
    run(s, acc, sym, mb("10:02", 149.0))
    assert s.scalars(select(DayOrder).where(DayOrder.position_id == pos.id,
                                            DayOrder.side == "COVER")).all() == []


def test_day_short_strategy_enters(s):
    st = create_strategy(s, name="Short above 50", kind="DAY", definition={
        "markets": ["CA"], "direction": "SHORT",
        "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                     "right": {"kind": "number", "value": 50}}],
        "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "R", "r": 2}})
    acc = auto_account(s, [st])
    update_account(s, acc.id, short_enabled=True)
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    [order] = s.scalars(select(DayOrder).where(DayOrder.account_id == acc.id)).all()
    assert (order.side, order.strategy_id, order.status) == ("SHORT", st.id, "PENDING")
    feed.minute("10:01", {sym: 100.0})
    assert order.status == "FILLED"
    pos = s.get(Position, order.position_id)
    assert (pos.direction, pos.strategy_id) == ("SHORT", st.id)
    assert s.get(Trade, order.trade_id).reason == "SIGNAL"
    feed.minute("10:02", {sym: 100.0})  # one entry a day per strategy and stock
    assert len(s.scalars(select(DayOrder).where(DayOrder.account_id == acc.id)).all()) == 1


def test_day_short_strategy_uses_short_stocks(s):
    from invstr.day.engine import MinuteContext, run_minute

    st = create_strategy(s, name="Short above 50", kind="DAY", definition={
        "markets": ["CA"], "direction": "SHORT",
        "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                     "right": {"kind": "number", "value": 50}}],
        "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "R", "r": 2}})
    acc = auto_account(s, [st])
    update_account(s, acc.id, short_enabled=True)
    sym = symbol(s, "SHOP")
    b = mb("10:00", 100.0)
    frame = pd.DataFrame([(b.open, b.high, b.low, b.close, b.volume, "ibkr")],
                         columns=["open", "high", "low", "close", "volume", "source"],
                         index=pd.DatetimeIndex([b.ts], name="ts"))
    ctx = MinuteContext(day_frames={sym.id: frame}, history={}, prev_close={},
                        stocks={acc.id: {sym.id}}, close_ts={sym.id: CLOSE},
                        symbols={sym.id: sym}, short_stocks={acc.id: set()})
    run_minute(s, acc.id, minute=utc("10:00"), bars={sym.id: b}, watch=[sym.id], context=ctx)
    assert s.scalars(select(DayOrder).where(DayOrder.account_id == acc.id)).all() == []


def test_day_short_sell_rule_covers(s):
    st = create_strategy(s, name="Short", kind="DAY", definition={
        "markets": ["CA"], "direction": "SHORT",
        "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                     "right": {"kind": "number", "value": 50}}],
        "sell_any": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                      "right": {"kind": "number", "value": 100.5}}],
        "stop": {"kind": "PCT", "pct": 5}, "target": {"kind": "NONE"}})
    acc = auto_account(s, [st])
    update_account(s, acc.id, short_enabled=True)
    sym = symbol(s, "SHOP")
    feed = Feed(s, acc, [sym], {sym.id})
    feed.minute("10:00", {sym: 100.0})
    feed.minute("10:01", {sym: 100.0})
    feed.minute("10:02", {sym: 101.0})
    [cover] = s.scalars(select(DayOrder).where(DayOrder.account_id == acc.id,
                                               DayOrder.side == "COVER")).all()
    assert (cover.reason, cover.status) == ("RULE", "PENDING")


def test_day_stocks_by_direction(s):
    from invstr.day.scan import day_stocks

    def strat(name, direction):
        return create_strategy(s, name=name, kind="DAY", definition={
            "markets": ["CA"], "direction": direction,
            "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                         "right": {"kind": "number", "value": 50}}],
            "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "R", "r": 2}})

    acc = auto_account(s, [strat("Long", "LONG"), strat("Short", "SHORT")])
    update_account(s, acc.id, scan_on=True, scan_markets=["CA"], watchlists_all=False,
                   watchlist_ids=[])
    up, down = symbol(s, "SHOP"), symbol(s, "RY")
    s.add_all([DayScan(date=MON, market="CA", side="UP", symbol_id=up.id, rank=1, source="fake"),
               DayScan(date=MON, market="CA", side="DOWN", symbol_id=down.id, rank=1, source="fake")])
    s.flush()
    assert day_stocks(s, acc.id, MON, direction="LONG") == {up.id}
    assert day_stocks(s, acc.id, MON, direction="SHORT") == {down.id}
    assert day_stocks(s, acc.id, MON) == {up.id, down.id}
