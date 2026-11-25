from datetime import date, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import select

from invstr.accounts import create_account, day_settings
from invstr.day.data import MinuteBar, store_minutes
from invstr.day.engine import process_bar
from invstr.day.orders import BracketRequest, cancel_day_order, place_bracket, sell_now
from invstr.day.rules import StopSpec, TargetSpec
from invstr.models import Bar, CashEntry, DayEvent, DayOrder, FxRate, Position, Trade
from invstr.money import px
from invstr.paper.cash import balances
from invstr.sizing import stop_for
from tests.paper.helpers import symbol as bare_symbol

MON = date(2026, 11, 23)  # EST: 09:30 Toronto = 14:30 UTC, close 21:00 UTC
CLOSE = datetime(2026, 11, 23, 21, 0)


def utc(hhmm: str, day: date = MON) -> datetime:
    """Naive UTC for a Toronto wall time on `day` (EST, UTC-5, in late November)."""
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m) + timedelta(hours=5)


def symbol(s, ticker, currency="CAD", close=100.0):
    """A stock with a daily close (FRI) so buys have a price to estimate from."""
    sym = bare_symbol(s, ticker, currency)
    s.add(Bar(symbol_id=sym.id, date=date(2026, 11, 20), open=close, high=close, low=close,
              close=close, adj_close=close, volume=1000, source="fake"))
    s.flush()
    return sym


def mb(hhmm, o, h=None, lo=None, c=None, day=MON, v=1000):
    c = o if c is None else c
    h = max(o, c) + 0.2 if h is None else h
    lo = min(o, c) - 0.2 if lo is None else lo
    return MinuteBar(utc(hhmm, day), o, h, lo, c, v)


def day_account(s, name="Day", cad=25000, usd=0, **settings):
    acc = create_account(s, name, kind="DAY", starting_cash_cad=Decimal(cad), on=MON,
                         day_settings=settings or None)
    if usd:
        s.add(CashEntry(account_id=acc.id, date=MON, currency="USD", amount=Decimal(usd),
                        kind="DEPOSIT"))
        s.flush()
    return acc


def bracket(sym, shares="10", order_type="MARKET", limit=None, stop=None, target=None, **kw):
    return BracketRequest(
        symbol_id=sym.id, shares=None if shares is None else Decimal(shares),
        risk_sized=shares is None, order_type=order_type,
        limit_price=None if limit is None else Decimal(limit),
        stop=stop or StopSpec(kind="PCT", pct=1), target=target or TargetSpec(kind="R", r=2),
        **kw)


def run(s, acc, sym, bar, close_ts=CLOSE, day_df=None):
    return process_bar(s, acc.id, sym.id, bar, settings=day_settings(s, acc.id),
                       close_ts=close_ts, day_df=day_df)


def events(s, acc):
    return [e.text for e in s.scalars(select(DayEvent).where(DayEvent.account_id == acc.id)
                                      .order_by(DayEvent.id))]


def bought(s, acc, sym, at="10:00", fill="10:01", open_=100.0, **kw):
    """Place a bracket at `at` and fill it on the `fill` bar; returns the position."""
    order = place_bracket(s, acc.id, bracket(sym, **kw), at=utc(at))
    run(s, acc, sym, mb(fill, open_, h=open_ + 0.1, lo=open_ - 0.1))
    assert order.status == "FILLED"
    return s.get(Position, order.position_id)


def test_market_bracket_fills_next_bar_open_plus_slippage(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    assert order.status == "PENDING" and order.fill_after == utc("10:01")
    run(s, acc, sym, mb("10:00", 99.0))
    assert order.status == "PENDING"  # not before fill_after
    run(s, acc, sym, mb("10:01", 100.0, h=100.5, lo=99.5))
    assert order.status == "FILLED" and order.filled_at == utc("10:01")
    pos = s.get(Position, order.position_id)
    fill = px("100.05")  # 100 x 1.0005
    assert pos.avg_cost == fill and pos.shares == Decimal(10)
    assert pos.stop_price == stop_for(fill, Decimal(1)) == px("99.0495")
    assert pos.target_price == px(fill + 2 * (fill - pos.stop_price))
    assert pos.opened_at == utc("10:01") and pos.status == "OPEN" and pos.strategy_id is None
    t = s.get(Trade, order.trade_id)
    assert (t.side, t.reason, t.price, t.filled_at) == ("BUY", "MANUAL", fill, utc("10:01"))
    assert balances(s, account_id=acc.id)["CAD"] == Decimal("23999.50")
    assert events(s, acc)[-1] == "Bought SHOP 10 @ 100.05, stop 99.0495, target 102.051"


def test_pct_target_and_no_target(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym, target=TargetSpec(kind="PCT", pct=2))
    assert pos.target_price == px(px("100.05") * Decimal("1.02"))
    pos2 = bought(s, acc, sym, at="10:05", fill="10:06", target=TargetSpec(kind="NONE"))
    assert pos2.target_price is None


def test_limit_buy_not_reached_waits_then_cancelled_at_close(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym, order_type="LIMIT", limit="95"),
                          at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert order.status == "PENDING"
    run(s, acc, sym, mb("15:59", 99.0))
    assert order.status == "CANCELLED" and "close" in order.note
    assert s.scalars(select(Position).where(Position.account_id == acc.id)).all() == []
    assert "Cancelled SHOP buy 10: not filled by the close" in events(s, acc)


def test_limit_buy_reached_fills_at_min_open_limit_plus_slippage(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym, order_type="LIMIT", limit="99"),
                          at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0, h=100.2, lo=98.5))
    assert order.status == "FILLED"
    assert s.get(Trade, order.trade_id).price == px(Decimal(99) * Decimal("1.0005"))


def test_usd_buy_with_only_cad_converts_with_fee(s):
    s.add(FxRate(date=MON, usd_cad=Decimal("1.40"), source="fake"))
    acc = day_account(s)
    sym = symbol(s, "AMD", "USD")
    order = place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert order.status == "FILLED"
    t = s.get(Trade, order.trade_id)
    assert t.fx_rate == Decimal("1.40") and t.currency == "USD"
    kinds = {e.kind: e.amount for e in s.scalars(
        select(CashEntry).where(CashEntry.trade_id == t.id))}
    assert kinds["FX_CHARGE"] == Decimal("-21.01")  # 1.5% of 1400.70
    bal = balances(s, account_id=acc.id)
    assert bal == {"CAD": Decimal("23578.29"), "USD": Decimal("0.00")}


def test_usd_buy_with_usd_cash_pays_no_fee(s):
    s.add(FxRate(date=MON, usd_cad=Decimal("1.40"), source="fake"))
    acc = day_account(s, usd=25000)
    sym = symbol(s, "AMD", "USD")
    order = place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert not s.scalars(select(CashEntry).where(CashEntry.kind == "FX_CHARGE")).all()
    assert balances(s, account_id=acc.id)["USD"] == Decimal("23999.50")
    assert order.status == "FILLED"


def test_buy_cut_to_cash_and_refused_without_cash(s):
    # cash is checked, not reserved, when an order is placed: three orders pass the check
    acc = day_account(s, cad=1500, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    orders = [place_bracket(s, acc.id, bracket(sym), at=utc("10:00")) for _ in range(3)]
    run(s, acc, sym, mb("10:01", 100.0))
    first, cut, broke = orders
    assert first.status == "FILLED" and s.get(Trade, first.trade_id).shares == Decimal(10)
    assert cut.status == "FILLED" and cut.shares == Decimal(10)
    assert s.get(Trade, cut.trade_id).shares == Decimal(4)  # 499.50 / 100.05 = 4.99, whole shares
    assert "reduced" in cut.note
    assert broke.status == "REFUSED" and broke.note == "not enough cash"
    assert any("not enough cash" in t for t in events(s, acc))


def test_place_bracket_refuses_investing_account(s):
    inv = create_account(s, "Invest", starting_cash_cad=Decimal(1000), on=MON)
    sym = symbol(s, "AMD", "USD")
    with pytest.raises(ValueError, match="day-trading"):
        place_bracket(s, inv.id, bracket(sym), at=utc("10:00"))


def test_orders_when_closed_fill_from_next_session(s):
    s.add(FxRate(date=date(2026, 11, 20), usd_cad=Decimal("1.40"), source="fake"))
    acc = day_account(s)
    amd = symbol(s, "AMD", "USD")
    fri, sat, thanksgiving = date(2026, 11, 20), date(2026, 11, 21), date(2026, 11, 26)
    o1 = place_bracket(s, acc.id, bracket(amd), at=utc("17:00", fri))
    o2 = place_bracket(s, acc.id, bracket(amd), at=utc("11:00", sat))
    o3 = place_bracket(s, acc.id, bracket(amd), at=utc("10:00", thanksgiving))
    assert o1.fill_after == o2.fill_after == utc("09:30", MON)
    assert o3.fill_after == utc("09:30", date(2026, 11, 27))  # US half day, opens 09:30
    assert o1.status == o2.status == o3.status == "PENDING"


def test_before_open_fills_on_first_bar_and_after_close_next_session(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    early = place_bracket(s, acc.id, bracket(sym), at=utc("08:00"))
    assert early.fill_after == utc("09:30")
    late = place_bracket(s, acc.id, bracket(sym), at=utc("17:00"))
    assert late.fill_after == utc("09:30", date(2026, 11, 24))
    run(s, acc, sym, mb("15:59", 100.0))  # the close cancels only today's orders
    assert early.status == "FILLED" and late.status == "PENDING"


def test_bad_requests_refused(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    with pytest.raises(ValueError):
        place_bracket(s, acc.id, bracket(sym, order_type="LIMIT"), at=utc("10:00"))
    with pytest.raises(ValueError):
        place_bracket(s, acc.id, bracket(sym, shares="0"), at=utc("10:00"))
    with pytest.raises(ValueError):
        place_bracket(s, acc.id, bracket(sym, limit="99"), at=utc("10:00"))


def test_check_buy_reason_refuses(s, monkeypatch):
    from invstr.day import orders

    acc = day_account(s)
    sym = symbol(s, "SHOP")
    monkeypatch.setattr(orders, "check_buy", lambda *a, **k: "5 open would be exceeded")
    with pytest.raises(ValueError, match="5 open would be exceeded"):
        place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))


def test_risk_sized_shares(s):
    acc = day_account(s)  # C$25,000, risk 0.5% = 125, max position 25% = 6,250
    sym = symbol(s, "SHOP")
    store_minutes(s, sym.id, [mb("09:59", 100.0)], "yahoo")
    order = place_bracket(s, acc.id, bracket(sym, shares=None), at=utc("10:00"))
    # by risk: 125 / (100 - 99) = 125 shares; by size: 6249.99 / 100.05 (with slippage, a cent spare), so the
    # order passes the max size check
    assert order.shares == Decimal(62)  # 62.4686 rounded down to whole shares
    stop = StopSpec(kind="PCT", pct=5)
    o2 = place_bracket(s, acc.id, bracket(sym, shares=None, stop=stop), at=utc("10:00"))
    assert o2.shares == Decimal(25)  # 125 / 5


def test_risk_sized_under_one_share_refused(s):
    acc = day_account(s)  # max position 25% of C$25,000 = 6,250: one share costs more
    sym = symbol(s, "BIG")
    store_minutes(s, sym.id, [mb("09:59", 7000.0)], "yahoo")
    with pytest.raises(ValueError, match="buys less than 1 share"):
        place_bracket(s, acc.id, bracket(sym, shares=None), at=utc("10:00"))


def test_max_size_shares_is_whole():
    from invstr.day.limits import max_size_shares
    n = max_size_shares(Decimal(100), total_cad=Decimal(25000), max_pct=Decimal(25),
                        rate=Decimal(1), slippage_pct=Decimal("0.05"), commission=Decimal(0))
    assert n == Decimal(62)  # 62.4686 shares fit


def test_typed_fractional_buy_is_still_cut_to_four_places(s):
    acc = day_account(s, cad=1500, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    first = place_bracket(s, acc.id, bracket(sym, shares="10"), at=utc("10:00"))
    cut = place_bracket(s, acc.id, bracket(sym, shares="10.5"), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert first.status == "FILLED" and cut.status == "FILLED"
    assert s.get(Trade, cut.trade_id).shares == Decimal("4.9925")


def test_risk_sized_without_price_refused(s):
    acc = day_account(s)
    sym = bare_symbol(s, "SHOP")
    with pytest.raises(ValueError, match="price"):
        place_bracket(s, acc.id, bracket(sym, shares=None), at=utc("10:00"))


def test_sell_now_fills_on_next_bar(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    order = sell_now(s, acc.id, pos.id, at=utc("10:10"))
    assert (order.side, order.order_type, order.status) == ("SELL", "MARKET", "PENDING")
    assert order.fill_after == utc("10:11") and order.shares == pos.shares
    run(s, acc, sym, mb("10:11", 101.0, h=101.1, lo=100.9))
    assert order.status == "FILLED" and pos.status == "CLOSED"
    t = s.get(Trade, order.trade_id)
    assert (t.side, t.reason, t.price, t.filled_at) == (
        "SELL", "MANUAL", px(Decimal(101) * Decimal("0.9995")), utc("10:11"))
    assert events(s, acc)[-1] == "Sold SHOP 10 @ 100.9495 (sell now)"


def test_sell_now_closed_position_refused(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    sell_now(s, acc.id, pos.id, at=utc("10:10"))
    with pytest.raises(ValueError, match="pending sell"):
        sell_now(s, acc.id, pos.id, at=utc("10:10"))
    run(s, acc, sym, mb("10:11", 101.0))
    with pytest.raises(ValueError):
        sell_now(s, acc.id, pos.id, at=utc("10:12"))


def test_cancel_pending_order(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    cancel_day_order(s, acc.id, order.id, at=utc("10:00"))
    assert order.status == "CANCELLED"
    assert s.scalars(select(DayEvent).where(DayEvent.account_id == acc.id)).one().ts == utc(
        "10:00")
    run(s, acc, sym, mb("10:01", 100.0))
    assert order.status == "CANCELLED"
    assert events(s, acc)[-1] == "Cancelled SHOP buy 10"
    with pytest.raises(ValueError):
        cancel_day_order(s, acc.id, order.id)
    other = day_account(s, name="Other")
    with pytest.raises(LookupError):
        cancel_day_order(s, other.id, order.id)


def _frame(bars):
    idx = pd.DatetimeIndex([b.ts for b in bars], name="ts")
    return pd.DataFrame([(b.open, b.high, b.low, b.close, b.volume) for b in bars],
                        columns=["open", "high", "low", "close", "volume"], index=idx)


def test_level_stop_from_bars_before_fill(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    morning = [mb(f"09:3{i}", 100.0, h=101.0, lo=98.0 + i * 0.1) for i in range(7)]
    stop = StopSpec(kind="LEVEL", level="or_low", buffer_pct=0.5)
    order = place_bracket(s, acc.id, bracket(sym, stop=stop), at=utc("09:36"))
    assert order.stop["or_minutes"] == 5
    fill_bar = mb("09:37", 100.0, h=100.5, lo=99.5)
    # a fill-bar low of 90 must not move the level (no look-ahead)
    run(s, acc, sym, fill_bar, day_df=_frame(morning + [mb("09:37", 100.0, lo=90.0)]))
    pos = s.get(Position, order.position_id)
    assert pos.stop_price == px(Decimal(98) * Decimal("0.995"))


def test_level_or_minutes_from_strategy_rules(s):
    from invstr.day.library import DAY_LIBRARY
    from invstr.strategies import create_strategy

    acc = day_account(s)
    sym = symbol(s, "SHOP")
    defn = DAY_LIBRARY[0][1]  # ORB + VWAP: 5-minute range; make it 15
    defn = {**defn, "buy_all": [
        {**c, "left": {**c["left"], "params": {"minutes": 15}}}
        if c["left"].get("indicator") == "or_high" else
        {**c, "right": {**c["right"], "params": {"minutes": 15}}}
        if (c.get("right") or {}).get("indicator") == "or_high" else c
        for c in defn["buy_all"]]}
    st = create_strategy(s, name="ORB15", definition=defn, kind="DAY")
    stop = StopSpec(kind="LEVEL", level="or_low")
    order = place_bracket(s, acc.id, bracket(sym, stop=stop, strategy_id=st.id),
                          at=utc("10:00"))
    assert order.stop["or_minutes"] == 15


def test_level_unavailable_falls_back_to_one_pct_stop(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    stop = StopSpec(kind="LEVEL", level="vwap")
    target = TargetSpec(kind="LEVEL", level="day_high")
    order = place_bracket(s, acc.id, bracket(sym, stop=stop, target=target), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))  # no day_df
    pos = s.get(Position, order.position_id)
    assert pos.stop_price == stop_for(px("100.05"), Decimal(1)) and pos.target_price is None
    texts = events(s, acc)
    assert any("1% stop" in t for t in texts) and any("no target" in t for t in texts)


def test_price_stop_and_target_are_used_as_typed(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym, stop=StopSpec(kind="PRICE", price=98.5),
                                             target=TargetSpec(kind="PRICE", price=103)),
                          at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    pos = s.get(Position, order.position_id)
    assert pos.stop_price == px("98.5") and pos.target_price == px("103")


def test_wrong_side_price_stop_and_target_fall_back(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, bracket(sym, stop=StopSpec(kind="PRICE", price=101),
                                             target=TargetSpec(kind="PRICE", price=100)),
                          at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    pos = s.get(Position, order.position_id)
    assert pos.stop_price == stop_for(px("100.05"), Decimal(1)) and pos.target_price is None
    texts = events(s, acc)
    assert any("1% stop" in t for t in texts) and any("no target" in t for t in texts)


def test_strategy_buy_is_signal(s):
    from invstr.day.library import DAY_LIBRARY
    from invstr.strategies import create_strategy

    acc = day_account(s)
    sym = symbol(s, "SHOP")
    st = create_strategy(s, name="ORB", definition=DAY_LIBRARY[0][1],
                         kind="DAY")
    order = place_bracket(s, acc.id, bracket(sym, strategy_id=st.id), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0))
    assert s.get(Trade, order.trade_id).reason == "SIGNAL"
    assert s.get(Position, order.position_id).strategy_id == st.id
    assert s.scalar(select(DayOrder.strategy_id).where(DayOrder.id == order.id)) == st.id
