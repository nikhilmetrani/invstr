from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select

from invstr.accounts import day_settings, update_day_settings
from invstr.calendar import session_close_ts
from invstr.day.data import store_minutes
from invstr.day.engine import close_session
from invstr.day.orders import place_bracket, sell_now
from invstr.models import DayOrder, FxRate, Position, Trade
from invstr.money import px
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

SLIP = Decimal("0.9995")
STOP = px("99.0495")  # 1% under the 100.05 fill
TARGET = px("102.051")  # 2R


def sells(s, pos):
    return list(s.scalars(select(Trade).where(Trade.position_id == pos.id,
                                              Trade.side == "SELL")))


def test_stop_and_target_in_one_bar_is_the_stop(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    assert (pos.stop_price, pos.target_price) == (STOP, TARGET)
    run(s, acc, sym, mb("10:02", 100.0, h=103.0, lo=98.0))
    [t] = sells(s, pos)
    assert (t.reason, t.price, t.filled_at) == ("STOP", px(STOP * SLIP), utc("10:02"))
    assert pos.status == "CLOSED"
    assert events(s, acc)[-1] == "SHOP stop hit, sold 10 @ 99.00"  # 98.99997 to 4 places


def test_gap_below_stop_fills_at_open(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("10:02", 98.0, h=98.5, lo=97.5))
    [t] = sells(s, pos)
    assert (t.reason, t.price) == ("STOP", px(Decimal(98) * SLIP))


def test_target_hit_fills_at_target_or_open_above_it(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("10:02", 101.0, h=102.5, lo=100.8))
    [t] = sells(s, pos)
    assert (t.reason, t.price) == ("TARGET", px(TARGET * SLIP))
    assert t.realized_pnl > 0
    assert events(s, acc)[-1] == "SHOP target hit, sold 10 @ 102.00"
    pos2 = bought(s, acc, sym, at="10:05", fill="10:06")
    run(s, acc, sym, mb("10:07", 103.0, h=103.5, lo=102.8))
    [t2] = sells(s, pos2)
    assert t2.price == px(Decimal(103) * SLIP)


def test_untouched_position_stays_open(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("10:02", 100.0, h=101.0, lo=99.5))
    assert pos.status == "OPEN" and sells(s, pos) == []


def test_sell_at_close_on_last_bar(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("15:58", 100.5, c=100.6))
    assert pos.status == "OPEN"
    run(s, acc, sym, mb("15:59", 100.5, c=100.7))
    [t] = sells(s, pos)
    assert (t.reason, t.price, t.filled_at) == ("CLOSE", px(Decimal("100.7") * SLIP),
                                                utc("15:59"))
    assert events(s, acc)[-1] == "SHOP sold at the close, 10 @ 100.6497"


def test_us_half_day_close():
    half = date(2026, 11, 27)  # day after Thanksgiving: NYSE closes 13:00
    assert session_close_ts("USD", half) == datetime(2026, 11, 27, 18, 0)
    assert session_close_ts("CAD", half) == datetime(2026, 11, 27, 21, 0)
    assert session_close_ts("USD", date(2026, 11, 26)) is None  # Thanksgiving
    assert session_close_ts("USD", MON) == CLOSE


def test_half_day_sells_at_1259_bar(s):
    half = date(2026, 11, 27)
    s.add(FxRate(date=MON, usd_cad=Decimal("1.40"), source="fake"))
    acc = day_account(s, usd=25000)
    sym = symbol(s, "AMD", "USD")
    pos = bought(s, acc, sym)
    close = session_close_ts("USD", half)
    run(s, acc, sym, mb("12:58", 100.5, day=half), close_ts=close)
    assert pos.status == "OPEN"
    run(s, acc, sym, mb("12:59", 100.5, day=half), close_ts=close)
    [t] = sells(s, pos)
    assert t.reason == "CLOSE" and t.filled_at == utc("12:59", half)
    assert t.fx_rate == Decimal("1.40")


def test_sell_at_close_off_holds_overnight(s):
    acc = day_account(s, sell_at_close=False)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("15:59", 100.5))
    assert pos.status == "OPEN" and sells(s, pos) == []
    # still watched the next day: the stop works
    tue = date(2026, 11, 24)
    run(s, acc, sym, mb("09:30", 98.0, day=tue), close_ts=datetime(2026, 11, 24, 21, 0))
    [t] = sells(s, pos)
    assert t.reason == "STOP"


def test_change_mid_day_applies_from_next_close(s):
    acc = day_account(s)  # sell at close on
    sym = symbol(s, "SHOP")
    update_day_settings(s, acc.id, today=MON, sell_at_close=False)
    pos = bought(s, acc, sym)
    run(s, acc, sym, mb("15:59", 100.5))
    assert pos.status == "CLOSED"  # Monday's close still sells
    tue = date(2026, 11, 24)
    pos2 = bought(s, acc, sym, at="10:00", fill="10:01")
    pos2_bars = [mb("10:30", 100.0, day=tue), mb("15:59", 100.2, day=tue)]
    for b in pos2_bars:
        run(s, acc, sym, b, close_ts=datetime(2026, 11, 24, 21, 0))
    assert pos2.status == "OPEN"  # from Tuesday on, held

    acc2 = day_account(s, name="Off", sell_at_close=False)
    update_day_settings(s, acc2.id, today=MON, sell_at_close=True)
    pos3 = bought(s, acc2, sym)
    run(s, acc2, sym, mb("15:59", 100.5))
    assert pos3.status == "OPEN"  # turning it on waits for Tuesday's close
    run(s, acc2, sym, mb("15:59", 100.5, day=tue), close_ts=datetime(2026, 11, 24, 21, 0))
    assert pos3.status == "CLOSED"


def test_buy_filled_on_a_bar_is_checked_for_its_stop_only(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    o = place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    run(s, acc, sym, mb("10:01", 100.0, h=103.0, lo=99.9))  # target touched, not credited
    assert s.get(Position, o.position_id).status == "OPEN"
    o2 = place_bracket(s, acc.id, bracket(sym), at=utc("10:05"))
    run(s, acc, sym, mb("10:06", 100.0, h=100.1, lo=98.0))  # stop touched on the fill bar
    p2 = s.get(Position, o2.position_id)
    assert p2.status == "CLOSED" and sells(s, p2)[0].reason == "STOP"


def test_close_session_without_a_final_bar_uses_the_last_stored_bar(s, monkeypatch):
    from invstr.day import engine

    monkeypatch.setattr(engine, "_today", lambda: MON)
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    store_minutes(s, sym.id, [mb("15:50", 100.4, c=100.3)], "yahoo")
    run(s, acc, sym, mb("15:50", 100.4, c=100.3))
    assert pos.status == "OPEN"
    close_session(s, acc.id, sym.id, close_ts=CLOSE, last_bar=None,
                  settings=day_settings(s, acc.id))
    [t] = sells(s, pos)
    assert (t.reason, t.price, t.filled_at) == ("CLOSE", px(Decimal("100.3") * SLIP),
                                                utc("15:59"))
    assert "SHOP had no bar at the close; used its last price 100.30 from 15:50" in events(
        s, acc)


def test_close_cancels_pending_sell_of_a_position_it_sells(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    late = sell_now(s, acc.id, pos.id, at=utc("15:59").replace(second=30))
    assert late.fill_after == utc("09:30", date(2026, 11, 24))  # after today's last bar
    run(s, acc, sym, mb("15:59", 100.5))
    assert pos.status == "CLOSED" and sells(s, pos)[0].reason == "CLOSE"
    assert s.get(DayOrder, late.id).status == "CANCELLED"


def test_no_trade_uses_the_limit_reason(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, order_type="LIMIT", limit="101")
    run(s, acc, sym, mb("15:59", 100.5))
    assert "LIMIT" not in set(s.scalars(select(Trade.reason)))


def test_close_session_fallback_note_is_dated_when_not_today(s, monkeypatch):
    from invstr.day import engine

    monkeypatch.setattr(engine, "_today", lambda: date(2026, 11, 30))
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    store_minutes(s, sym.id, [mb("15:50", 100.4, c=100.3)], "yahoo")
    close_session(s, acc.id, sym.id, close_ts=CLOSE, last_bar=None,
                  settings=day_settings(s, acc.id))
    assert pos.status == "CLOSED"
    assert ("SHOP had no bar at the close; used its last price 100.30 from 15:50 on "
            "2026-11-23") in events(s, acc)


def test_close_session_fallback_only_uses_bars_of_that_day(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym)
    store_minutes(s, sym.id, [mb("15:50", 100.4, c=100.3)], "yahoo")  # Monday's, not Tuesday's
    tue_close = session_close_ts("CAD", date(2026, 11, 24))
    close_session(s, acc.id, sym.id, close_ts=tue_close, last_bar=None,
                  settings=day_settings(s, acc.id))
    assert pos.status == "OPEN" and sells(s, pos) == []
    assert events(s, acc)[-1] == "SHOP has no price today; not sold at the close"
