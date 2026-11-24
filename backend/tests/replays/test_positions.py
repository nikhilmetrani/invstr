"""A replay's positions: each buy paired with its sells, closed or marked at the last close."""

from datetime import date, datetime
from decimal import Decimal

from invstr.models import (
    AccountSnapshot,
    Bar,
    DayDailyBar,
    DayReplay,
    FxRate,
    IntradayBar,
    Position,
    Trade,
)
from invstr.replays.common import replay_positions
from tests.paper.helpers import symbol
from tests.replays.test_common import invest_strategy, queued

START, END = date(2026, 5, 29), date(2026, 11, 20)


def replay(s, **kw) -> DayReplay:
    rep = queued(s, invest_strategy(s), kind="INVESTING", **kw)
    rep.start, rep.end = START, END
    s.flush()
    return rep


def position(s, rep, sym, trades, closed=True) -> Position:
    """trades: (side, shares, price, day, pnl, reason, fx)."""
    pos = Position(account_id=rep.account_id, symbol_id=sym.id, shares=Decimal(0),
                   avg_cost=Decimal(100), opened_on=trades[0][3],
                   status="CLOSED" if closed else "OPEN")
    s.add(pos)
    s.flush()
    for side, n, price, day, pnl, reason, fx in trades:
        s.add(Trade(position_id=pos.id, side=side, shares=Decimal(n), price=Decimal(price),
                    currency=sym.currency, fill_date=day, reason=reason, fx_rate=Decimal(fx),
                    realized_pnl=None if pnl is None else Decimal(pnl)))
    s.flush()
    return pos


def buy(n, price, day, fx="1"):
    return ("BUY", n, price, day, None, "SIGNAL", fx)


def sell(n, price, day, pnl, reason="SIGNAL", fx="1"):
    return ("SELL", n, price, day, pnl, reason, fx)


def test_closed_cad_position(s):
    rep = replay(s)
    sym = symbol(s, "AAA")
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1)), sell(10, 110, date(2026, 6, 11), 100)])
    [r] = replay_positions(s, rep)
    assert (r["result_cad"], r["result_pct"], r["exit"], r["held_days"], r["open"]) == (
        "100.00", "10.00", "SIGNAL", 10, False)
    assert (r["cost_cad"], r["sell_price"], r["sold_date"]) == ("1000.00", "110.0000", "2026-06-11")


def test_usd_position_uses_fx(s):
    rep = replay(s)
    sym = symbol(s, "UUU", "USD")
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1), "1.40"),
                           sell(10, 105, date(2026, 6, 2), 50, fx="1.40")])
    [r] = replay_positions(s, rep)
    assert r["result_cad"] == "70.00" and r["cost_cad"] == "1400.00"


def test_adds_and_partial_sells_one_row(s):
    rep = replay(s)
    sym = symbol(s, "AAA")
    position(s, rep, sym, [buy(10, 100, date(2026, 5, 30)), buy(10, 110, date(2026, 6, 2)),
                           sell(10, 120, date(2026, 6, 5), 150, "SIGNAL"),
                           sell(10, 90, date(2026, 6, 9), -150, "STOP")])
    [r] = replay_positions(s, rep)
    assert (r["shares"], r["buy_price"], r["group"], r["exit"]) == (
        "20", "105.0000", "2026-05", "STOP")
    assert r["sell_price"] == "105.0000" and r["result_cad"] == "0.00"


def test_open_position_marked_at_last_close(s):
    rep = replay(s)
    sym = symbol(s, "AAA")
    s.add(Bar(symbol_id=sym.id, date=END, open=120, high=120, low=120, close=120,
              adj_close=120, volume=1, source="t"))
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1))], closed=False)
    [r] = replay_positions(s, rep)
    assert (r["open"], r["exit"], r["result_cad"], r["result_pct"]) == (
        True, "OPEN", "200.00", "20.00")
    assert r["sold_at"] is None and r["held_days"] == (END - date(2026, 6, 1)).days


def test_open_usd_position_marked_with_fx(s):
    rep = replay(s)
    sym = symbol(s, "UUU", "USD")
    s.add(FxRate(date=END, usd_cad=Decimal("1.50"), source="t"))
    s.add(Bar(symbol_id=sym.id, date=END, open=110, high=110, low=110, close=110,
              adj_close=110, volume=1, source="t"))
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1), "1.40")], closed=False)
    [r] = replay_positions(s, rep)
    assert r["result_cad"] == "150.00" and r["cost_cad"] == "1400.00"


def test_open_position_without_price(s):
    rep = replay(s)
    position(s, rep, symbol(s, "AAA"), [buy(10, 100, date(2026, 6, 1))], closed=False)
    [r] = replay_positions(s, rep)
    assert r["result_cad"] is None and r["result_pct"] is None and r["open"]


def test_rebuy_is_new_row(s):
    rep = replay(s)
    sym = symbol(s, "AAA")
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1)), sell(10, 101, date(2026, 6, 2), 10)])
    position(s, rep, sym, [buy(5, 100, date(2026, 7, 1)), sell(5, 99, date(2026, 7, 2), -5)])
    rows = replay_positions(s, rep)
    assert [r["group"] for r in rows] == ["2026-06", "2026-07"]
    assert rows[0]["position_id"] != rows[1]["position_id"]


def test_day_replay_times_and_minutes(s):
    rep = replay(s)
    rep.kind, rep.start, rep.end = "DAY", date(2026, 11, 23), date(2026, 11, 23)
    sym = symbol(s, "AAA")
    pos = position(s, rep, sym, [buy(10, 100, date(2026, 11, 23)),
                                 sell(10, 101, date(2026, 11, 23), 10, "TARGET")])
    for t, h, m in zip(pos_trades(s, pos), (14, 15), (45, 15), strict=True):
        t.filled_at = datetime(2026, 11, 23, h, m)
    s.add(IntradayBar(symbol_id=sym.id, ts=datetime(2026, 11, 23, 15, 15), open=1, high=1,
                      low=1, close=1, volume=1, source="t"))
    [r] = replay_positions(s, rep)
    assert (r["bought_at"], r["sold_at"], r["held_minutes"], r["group"]) == (
        "2026-11-23T09:45:00", "2026-11-23T10:15:00", 30, "2026-11-23")


def pos_trades(s, pos):
    from sqlalchemy import select
    return list(s.scalars(select(Trade).where(Trade.position_id == pos.id).order_by(Trade.id)))


def snap(s, rep, day):
    s.add(AccountSnapshot(account_id=rep.account_id, date=day, total_cad=Decimal(1),
                          net_deposits_cad=Decimal(1), usd_cad=Decimal(1)))
    s.flush()


def test_stopped_replay_marks_at_last_snapshot_day(s):
    rep = replay(s)
    rep.status = "STOPPED"
    sym = symbol(s, "AAA")
    stop_day = date(2026, 8, 3)
    snap(s, rep, date(2026, 7, 30))
    snap(s, rep, stop_day)
    for d, c in ((stop_day, 130), (END, 200)):
        s.add(Bar(symbol_id=sym.id, date=d, open=c, high=c, low=c, close=c, adj_close=c,
                  volume=1, source="t"))
    position(s, rep, sym, [buy(10, 100, date(2026, 6, 1))], closed=False)
    [r] = replay_positions(s, rep)
    assert r["result_cad"] == "300.00"
    assert r["held_days"] == (stop_day - date(2026, 6, 1)).days


def test_open_day_position_minute_mark_and_minutes(s):
    rep = replay(s)
    rep.kind, rep.start, rep.end = "DAY", date(2026, 11, 23), date(2026, 11, 23)
    sym = symbol(s, "AAA")
    pos = position(s, rep, sym, [buy(10, 100, date(2026, 11, 23))], closed=False)
    pos_trades(s, pos)[0].filled_at = datetime(2026, 11, 23, 14, 45)
    for ts, c in ((datetime(2026, 11, 23, 15, 0), 105), (datetime(2026, 11, 23, 20, 55), 110),
                  (datetime(2026, 11, 24, 15, 0), 999)):
        s.add(IntradayBar(symbol_id=sym.id, ts=ts, open=c, high=c, low=c, close=c, volume=1,
                          source="t"))
    [r] = replay_positions(s, rep)
    assert r["open"] and r["result_cad"] == "100.00"
    assert r["held_minutes"] == 370


def test_open_day_position_falls_back_to_daily_bar(s):
    rep = replay(s)
    rep.kind, rep.start, rep.end = "DAY", date(2026, 11, 23), date(2026, 11, 23)
    sym = symbol(s, "AAA")
    s.add(DayDailyBar(symbol_id=sym.id, date=date(2026, 11, 23), open=1,
                      close=120, volume=1, source="t"))
    position(s, rep, sym, [buy(10, 100, date(2026, 11, 23))], closed=False)
    [r] = replay_positions(s, rep)
    assert r["result_cad"] == "200.00" and r["held_minutes"] is None
