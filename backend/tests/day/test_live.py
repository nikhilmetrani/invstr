"""The live loop (spec 3.2, 3.6, 3.7): ticks, minutes in order, outages, the close, live_state."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from invstr.accounts import create_account, set_account_strategies, update_account
from invstr.calendar import TORONTO
from invstr.day import live
from invstr.day.data import MinuteBar
from invstr.day.live import DAY_LOCK, DayLive, live_state
from invstr.day.orders import place_bracket
from invstr.db import make_session_factory
from invstr.engine.daily_run import RUN_LOCK
from invstr.mcp.write_tools import Outcome, Preview, two_step
from invstr.models import DayEvent, DayOrder, DayScan, FxRate, IntradayBar, Position, Trade
from invstr.strategies import create_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.day.test_orders import MON, bracket, symbol, utc
from tests.day.test_orders import day_account as new_day_account
from tests.day.test_scan import FakeIntraday, hit, minutes, scan_strategy, watchlist

THANKSGIVING_CA = date(2026, 10, 12)  # TSX closed, NYSE open (EDT, UTC-4)


class Clock:
    def __init__(self, hhmm="10:00", day=MON):
        self.set(hhmm, day)

    def set(self, hhmm, day=None, second=0):
        day = day or self.now.date()
        h, m = map(int, hhmm.split(":"))
        self.now = datetime(day.year, day.month, day.day, h, m, second, tzinfo=TORONTO)

    def __call__(self):
        return self.now


@pytest.fixture
def sf(engine):
    return make_session_factory(engine)


def _bar(ts, o, h=None, lo=None, c=None, v=1000):
    c = o if c is None else c
    return MinuteBar(ts, o, max(o, c) + 0.1 if h is None else h,
                     min(o, c) - 0.1 if lo is None else lo, c, v)


def series(day, start, prices, v=1000):
    """Bars from Toronto `start`, one per price (a price or an (o, h, l, c) tuple)."""
    t0 = _edt(start, day) if day == THANKSGIVING_CA else utc(start, day)
    out = []
    for i, p in enumerate(prices):
        ts = t0 + timedelta(minutes=i)
        out.append(_bar(ts, *p, v=v) if isinstance(p, tuple) else _bar(ts, p, v=v))
    return out


def _edt(hhmm, day):
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m) + timedelta(hours=4)


def day_account(s, *args, scan=False, **kwargs):
    """A day account buying from every watchlist; its morning scan (US) only with `scan`."""
    acc = new_day_account(s, *args, **kwargs)
    update_account(s, acc.id, watchlists_all=True, scan_on=scan)
    return acc


def close_above(s, name, above, markets=("CA",)):
    defn = {"markets": list(markets),
            "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                         "right": {"kind": "number", "value": above}}],
            "stop": {"kind": "PCT", "pct": 1}}
    return create_strategy(s, name=name, definition=defn, kind="DAY")


def recorder(monkeypatch):
    calls = []
    real = live.run_minute

    def rec(s, account_id, *, minute, bars, watch, context, buy_symbols=None):
        calls.append((account_id, minute, tuple(sorted(bars))))
        return real(s, account_id, minute=minute, bars=bars, watch=watch, context=context,
                    buy_symbols=buy_symbols)

    monkeypatch.setattr(live, "run_minute", rec)
    return calls


def setup_watch(sf, tickers=("SHOP",), currency="CAD", accounts=1, auto=False):
    """DAY accounts watching `tickers` through one strategy's watchlist; returns ids."""
    with sf() as s:
        syms = [symbol(s, t, currency) for t in tickers]
        watchlist(s, "Day", syms)
        st = close_above(s, "Above", 1e6, markets=("CA",) if currency == "CAD" else ("US",))
        accs = []
        for i in range(accounts):
            acc = day_account(s, name=f"Day {i}")
            set_account_strategies(s, acc.id, [st.id])
            update_account(s, acc.id, auto_trade=auto)
            accs.append(acc.id)
        s.commit()
        return [sym.id for sym in syms], accs, st.id


def test_tick_outside_hours_or_weekend_does_nothing(sf):
    setup_watch(sf)
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "09:30", [100] * 30)})
    clock = Clock("09:29")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()
    clock.set("16:31")
    loop.tick()
    clock.set("12:00", date(2026, 11, 22))  # Sunday
    loop.tick()
    assert src.fetches == []
    with sf() as s:
        assert s.scalars(select(DayEvent)).all() == []


def test_tick_without_day_accounts_does_nothing(sf):
    with sf() as s:
        create_account(s, "Invest", starting_cash_cad=Decimal(1000), on=MON)
        s.commit()
    src = FakeIntraday()
    DayLive(sf, [src], clock=Clock("10:00")).tick()
    assert src.fetches == [] and src.scans == []


def test_two_ticks_process_each_new_minute_once_and_in_order(sf, monkeypatch):
    calls = recorder(monkeypatch)
    (shop, ry), (a1, a2), _ = setup_watch(sf, ("SHOP", "RY"), accounts=2)
    with sf() as s:  # a REPLAY account is never processed by the live loop
        rep = create_account(s, "Replay", kind="DAY", starting_cash_cad=Decimal(1000), on=MON)
        rep.kind = "REPLAY"
        s.commit()
    bars = {("SHOP", MON): series(MON, "09:30", [100] * 10),
            ("RY", MON): series(MON, "09:30", [50] * 10)}
    src = FakeIntraday(bars=bars)
    clock = Clock("09:33")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # 09:30, 09:31, 09:32 have completed
    clock.set("09:35", second=1)
    loop.tick()  # 09:33, 09:34
    loop.tick()  # nothing new
    DayLive(sf, [src], clock=clock).tick()  # a restart: nothing new either
    clock.set("09:36", second=2)
    DayLive(sf, [src], clock=clock).tick()  # 09:35
    both = (shop, ry)
    want = [(a, utc(t), both) for t in ("09:30", "09:31", "09:32", "09:33", "09:34", "09:35")
            for a in (a1, a2)]
    assert calls == want
    with sf() as s:
        assert s.scalar(select(IntradayBar.ts).where(IntradayBar.symbol_id == shop)
                        .order_by(IntradayBar.ts.desc()).limit(1)) == utc("09:35")


def test_tsx_holiday_skips_canadian_stocks_while_us_trades(sf, monkeypatch):
    calls = recorder(monkeypatch)
    day = THANKSGIVING_CA
    with sf() as s:
        aapl, ry = symbol(s, "AAPL", "USD"), symbol(s, "RY")
        watchlist(s, "Both", [aapl, ry])
        st = close_above(s, "Both", 1e6, markets=("US", "CA"))
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        s.commit()
        aapl_id, acc_id = aapl.id, acc.id
    src = FakeIntraday(bars={("AAPL", day): series(day, "09:30", [200] * 5),
                             ("RY", day): series(day, "09:30", [50] * 5)})
    clock = Clock("09:33", day)
    DayLive(sf, [src], clock=clock).tick()
    assert {t for t, _ in src.fetches} == {"AAPL"}
    assert [c[2] for c in calls] == [(aapl_id,)] * 3 and {c[0] for c in calls} == {acc_id}


def test_outage_pauses_buys_then_missed_minutes_settle_in_order(sf):
    with sf() as s:
        shop, ry = symbol(s, "SHOP"), symbol(s, "RY", close=40.0)
        watchlist(s, "Day", [shop, ry])
        st = close_above(s, "Above 50", 50.0)
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        update_account(s, acc.id, auto_trade=True)
        order = place_bracket(s, acc.id, bracket(shop), at=utc("09:59"))  # stop at 1%
        s.commit()
        acc_id, order_id, ry_id = acc.id, order.id, ry.id
    # RY's close is above 50 only in the minutes prices were unavailable (10:01-10:03);
    # SHOP's 10:02 low crosses the stop.
    bars = {("SHOP", MON): series(MON, "10:00", [100, 100, (99.5, 99.6, 98.0, 98.5), 98.5,
                                                 98.5, 98.5]),
            ("RY", MON): series(MON, "10:00", [40, 60, 60, 60, 40, 40])}
    src = FakeIntraday(bars=bars)
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # 10:00: the bracket fills
    src.fail = True
    for t in ("10:02", "10:03", "10:04"):
        clock.set(t)
        loop.tick()
    with sf() as s:
        assert s.get(DayOrder, order_id).status == "FILLED"
        assert s.get(Position, s.get(DayOrder, order_id).position_id).status == "OPEN"
    src.fail = False
    clock.set("10:05")
    loop.tick()  # 10:01-10:04 in order; buys only on the newest minute
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")
                                          .order_by(DayEvent.id))]
        assert data == ["Prices unavailable since 10:01; new buys paused",
                        ("Prices back; 4 missed minutes (10:01–10:04) processed in order, "
                        "no new buys on them")]
        pos = s.get(Position, s.get(DayOrder, order_id).position_id)
        assert pos.status == "CLOSED"
        sell = s.scalar(select(Trade).where(Trade.position_id == pos.id, Trade.side == "SELL"))
        assert (sell.reason, sell.filled_at) == ("STOP", utc("10:02"))
        buys = s.scalars(select(DayOrder).where(DayOrder.account_id == acc_id,
                                                DayOrder.symbol_id == ry_id)).all()
        assert buys == []
    clock.set("10:06")
    loop.tick()  # 10:05: RY at 40, still no buy
    with sf() as s:
        assert len(s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")).all()) == 2


def test_buy_on_the_newest_minute(sf):
    with sf() as s:
        ry = symbol(s, "RY", close=40.0)
        watchlist(s, "Day", [ry])
        st = close_above(s, "Above 50", 50.0)
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        update_account(s, acc.id, auto_trade=True)
        s.commit()
        acc_id = acc.id
    src = FakeIntraday(bars={("RY", MON): series(MON, "10:00", [40, 60, 60, 60])})
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()
    clock.set("10:02")
    loop.tick()  # 10:01: RY above 50 -> a strategy buy filling at 10:02
    clock.set("10:03")
    loop.tick()
    with sf() as s:
        [order] = s.scalars(select(DayOrder).where(DayOrder.account_id == acc_id)).all()
        assert (order.placed_at, order.status, order.filled_at) == \
            (utc("10:01"), "FILLED", utc("10:02"))


def test_tick_skips_while_day_lock_held_and_ignores_run_lock(sf, monkeypatch):
    calls = recorder(monkeypatch)
    setup_watch(sf)
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "10:00", [100] * 3)})
    clock = Clock("10:02")
    assert DAY_LOCK.acquire()
    try:
        DayLive(sf, [src], clock=clock).tick()
    finally:
        DAY_LOCK.release()
    assert src.fetches == [] and calls == []

    # The daily run's lock held: the loop still runs. While the loop runs, Claude's write
    # tools (which take RUN_LOCK) aren't refused.
    seen = []

    def during_tick():
        assert DAY_LOCK.locked()
        state = SimpleNamespace(session_factory=sf, clock=clock)
        out = two_step(state, "test", {"reason": "why"}, None, None,
                       lambda s: Outcome(Preview("Nothing")))
        seen.append(out["summary"])

    src.on_fetch = during_tick
    DayLive(sf, [src], clock=clock).tick()
    assert seen == ["Nothing."]
    assert len(calls) == 2

    src.on_fetch = None
    assert RUN_LOCK.acquire()
    try:
        clock.set("10:03")
        DayLive(sf, [src], clock=clock).tick()
    finally:
        RUN_LOCK.release()
    assert len(calls) == 3 and not DAY_LOCK.locked()


def test_scan_runs_once_after_the_opening_range_and_delay(sf):
    with sf() as s:
        acc = day_account(s, scan=True)
        update_account(s, acc.id, scan_top_n=1)
        st = scan_strategy(s)
        set_account_strategies(s, acc.id, [st.id])
        s.commit()
    src = FakeIntraday(hits={"US": [hit("AAA"), hit("BBB")]},
                       bars={("AAA", MON): minutes(MON, "09:30", 60)})
    clock = Clock("09:49")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # no bars seen yet: a 15-minute delay is assumed
    assert src.scans == []
    clock.set("09:50")
    loop.tick()
    assert src.scans == ["US"]
    clock.set("09:51")
    loop.tick()
    DayLive(sf, [src], clock=clock).tick()  # a restart doesn't scan again
    assert src.scans == ["US"]
    with sf() as s:
        assert len(s.scalars(select(DayScan)).all()) == 2
    # AAA (the top pick) is now watched and fetched each tick
    assert ("AAA", MON) in src.fetches[-1:]


def test_close_sweep_sells_a_stock_without_a_final_bar(sf):
    with sf() as s:
        shop = symbol(s, "SHOP")
        watchlist(s, "Day", [shop])
        st = close_above(s, "Never", 1e6)
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        order = place_bracket(s, acc.id, bracket(shop, stop=None), at=utc("15:29"))
        s.commit()
        order_id = order.id
    # bars stop at 15:50; no final bar arrives
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "15:40", [100] * 11)})
    clock = Clock("15:52")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()
    clock.set("16:05")
    loop.tick()
    with sf() as s:
        pos = s.get(Position, s.get(DayOrder, order_id).position_id)
        assert pos.status == "OPEN"
    clock.set("16:16")  # close + the assumed 15-minute delay + a minute
    loop.tick()
    with sf() as s:
        pos = s.get(Position, s.get(DayOrder, order_id).position_id)
        assert pos.status == "CLOSED"
        texts = [e.text for e in s.scalars(select(DayEvent).order_by(DayEvent.id))]
        assert "SHOP had no bar at the close; used its last price 100.00 from 15:50" in texts
        assert texts[-1].startswith("SHOP sold at the close")
    loop.tick()  # swept once
    with sf() as s:
        assert len([e for e in s.scalars(select(DayEvent))
                    if "no bar at the close" in e.text]) == 1


def test_live_state_shape(sf):
    with sf() as s:
        shop, ry = symbol(s, "SHOP"), symbol(s, "RY")
        aapl = symbol(s, "AAPL", "USD")
        watchlist(s, "Day", [shop, ry])
        st = close_above(s, "Above", 1e6)
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        place_bracket(s, acc.id, bracket(shop), at=utc("09:59"))
        place_bracket(s, acc.id, bracket(ry), at=utc("09:59"))
        s.add(DayScan(date=MON, market="US", symbol_id=aapl.id, rank=1, gap_pct=4.5,
                      rel_volume=3.2, source="ibkr", reason="IBKR top % gainer"))
        s.commit()
        acc_id, aapl_id = acc.id, aapl.id
    src = FakeIntraday(bars={
        ("SHOP", MON): series(MON, "10:00", [100, 101, 101.5]),
        ("RY", MON): series(MON, "10:00", [100, (99.5, 99.6, 98.0, 98.5), 98.5])})
    clock = Clock("10:03")
    DayLive(sf, [src], clock=clock).tick()
    now = datetime(2026, 11, 23, 10, 20, tzinfo=TORONTO)
    with sf() as s:
        st_ = live_state(s, acc_id, now=now)
    assert set(st_) == {"as_of", "as_of_local", "delayed", "source", "pnl_cad", "limits",
                        "cash", "sell_at_close", "positions", "trades", "scan", "events"}
    assert st_["as_of"] == "2026-11-23T15:02:00" and st_["as_of_local"] == "10:02"
    assert st_["delayed"] is True and st_["source"] == "ibkr"
    assert st_["limits"]["trades"] == {"used": 2, "limit": 10}
    assert st_["limits"]["open"] == {"used": 1, "limit": 5}
    assert set(st_["limits"]["daily_loss"]) == {"used", "limit"}
    assert st_["limits"]["daily_loss"]["limit"] == "500.00"
    assert set(st_["cash"]) == {"CAD", "USD"} and isinstance(st_["cash"]["CAD"], str)
    assert st_["sell_at_close"] is True
    [p] = st_["positions"]
    assert p["ticker"] == "SHOP" and p["strategy"] is None and p["shares"] == "10"
    assert p["entry"] == "100.0500" and p["last"] == "101.5000" and p["stop"] == "99.0495"
    assert p["pnl"] == "14.50" and p["currency"] == "CAD"
    [t] = st_["trades"]
    assert t["ticker"] == "RY" and t["reason"] == "STOP" and t["time"] == "10:01"
    assert t["buy"] == "100.0500" and t["at"] == "2026-11-23T15:01:00"
    assert Decimal(t["pnl"]) < 0
    assert Decimal(st_["pnl_cad"]) == Decimal(t["pnl"]) + Decimal("14.50")
    [row] = st_["scan"]
    assert row == {"market": "US", "side": "UP", "rank": 1, "symbol_id": aapl_id, "ticker": "AAPL",
                   "gap_pct": 4.5, "rel_volume": 3.2, "source": "ibkr",
                   "reason": "IBKR top % gainer"}
    ev = st_["events"]
    assert ev[0]["text"].startswith("RY stop hit") and ev[0]["time"] == "10:01"
    assert set(ev[0]) == {"id", "at", "time", "kind", "text", "symbol_id", "strategy_id"}
    assert [e["id"] for e in ev] == sorted((e["id"] for e in ev), reverse=True)



def auto_setup(sf, specs, *, strategy=None, usd=0):
    """One auto-trading DAY account watching `specs` [(ticker, currency, daily close)] through
    one strategy (default: buys when the close is above 50) in their markets."""
    with sf() as s:
        syms = [symbol(s, t, c, close=close) for t, c, close in specs]
        if usd:
            s.add(FxRate(date=date(2026, 11, 20), usd_cad=Decimal("1.40"), source="fake"))
        watchlist(s, "Day", syms)
        markets = sorted({"US" if c == "USD" else "CA" for _, c, _ in specs}, reverse=True)
        if strategy is None:
            st = close_above(s, "Above 50", 50.0, markets=tuple(markets))
        else:
            st = create_strategy(s, name="Custom", definition={"markets": markets, **strategy},
                                 kind="DAY")
        acc = day_account(s, usd=usd)
        set_account_strategies(s, acc.id, [st.id])
        update_account(s, acc.id, auto_trade=True)
        s.commit()
        return acc.id, [sym.id for sym in syms]


def buy_orders(sf, acc_id):
    with sf() as s:
        return [(o.symbol_id, o.placed_at) for o in s.scalars(
            select(DayOrder).where(DayOrder.account_id == acc_id, DayOrder.side == "BUY")
            .order_by(DayOrder.id))]


def test_buy_checks_per_stock_when_markets_arrive_at_different_delays(sf):
    acc_id, (aapl, ry) = auto_setup(sf, [("AAPL", "USD", 40.0), ("RY", "CAD", 40.0)],
                                    usd=25000)
    us = FakeIntraday(name="ibkr", bars={("AAPL", MON): series(MON, "09:50", [40] * 10 + [60])})
    ca = FakeIntraday(name="yahoo", bars={("RY", MON): series(MON, "09:35", [40] * 10 + [60])})
    clock = Clock("10:00")
    loop = DayLive(sf, [us, ca], clock=clock)
    for t in ("10:00", "10:01"):
        clock.set(t)
        us.until, ca.until = utc(t), utc(t) - timedelta(minutes=15)  # live / 15 min late
        loop.tick()
    # AAPL's newest bar is 10:00, RY's 09:45: each is checked for buys on its own newest
    assert sorted(buy_orders(sf, acc_id)) == sorted([(aapl, utc("10:00")), (ry, utc("09:45"))])


def test_a_day_account_watches_and_buys_its_stocks_in_its_markets(sf):
    with sf() as s:
        ry, td = symbol(s, "RY", close=40.0), symbol(s, "TD", close=40.0)
        aapl = symbol(s, "AAPL", "USD", close=40.0)
        mine = watchlist(s, "Mine", [ry, aapl])  # AAPL is outside the strategy's markets
        watchlist(s, "Other", [td])  # not ticked
        st = close_above(s, "Above 50", 50.0)  # CA
        acc = day_account(s)
        update_account(s, acc.id, watchlists_all=False, watchlist_ids=[mine.id],
                       auto_trade=True)
        set_account_strategies(s, acc.id, [st.id])
        all_lists = day_account(s, name="All lists")  # every watchlist, same strategy
        set_account_strategies(s, all_lists.id, [st.id])
        update_account(s, all_lists.id, auto_trade=True)
        s.commit()
        acc_id, all_id, ids = acc.id, all_lists.id, (ry.id, td.id)
    src = FakeIntraday(bars={(t, MON): series(MON, "10:00", [40, 60])
                             for t in ("RY", "TD", "AAPL")})
    DayLive(sf, [src], clock=Clock("10:02")).tick()
    assert {t for t, _ in src.fetches} == {"RY", "TD"}  # AAPL: no account trades US
    assert [sid for sid, _ in buy_orders(sf, acc_id)] == [ids[0]]  # RY only
    assert sorted(sid for sid, _ in buy_orders(sf, all_id)) == sorted(ids)


def test_older_of_two_new_minutes_can_still_buy(sf):
    cross = {"buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                          "op": "crosses_above", "right": {"kind": "number", "value": 50}}],
             "stop": {"kind": "PCT", "pct": 1}}
    acc_id, (ry,) = auto_setup(sf, [("RY", "CAD", 40.0)], strategy=cross)
    src = FakeIntraday(bars={("RY", MON): series(MON, "10:00", [40, 60, 61, 61])})
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # 10:00
    clock.set("10:03")
    loop.tick()  # 10:01 (the cross) and 10:02 in one tick
    assert buy_orders(sf, acc_id) == [(ry, utc("10:01"))]
    with sf() as s:
        order = s.scalar(select(DayOrder).where(DayOrder.account_id == acc_id))
        assert (order.status, order.filled_at) == ("FILLED", utc("10:02"))


def test_restart_backlog_is_exits_only(sf):
    acc_id, _ = auto_setup(sf, [("RY", "CAD", 40.0)])
    src = FakeIntraday(bars={("RY", MON): series(MON, "10:00", [40] + [60] * 9)})
    clock = Clock("10:01")
    DayLive(sf, [src], clock=clock).tick()  # 10:00 processed, then the app stops
    clock.set("10:10")
    DayLive(sf, [src], clock=clock).tick()  # restarted: 10:01-10:09 at once
    assert buy_orders(sf, acc_id) == []
    with sf() as s:  # the markers moved on: the next tick buys on its new minute
        assert live.load_progress(s, MON).latest == utc("10:09")


def test_one_accounts_failing_minute_is_rolled_back_and_the_loop_moves_on(sf, monkeypatch):
    (shop,), (a1, a2), _ = setup_watch(sf, ("SHOP",), accounts=2)
    with sf() as s:
        o1 = place_bracket(s, a1, bracket(s.get(live.Symbol, shop)), at=utc("09:59"))
        o2 = place_bracket(s, a2, bracket(s.get(live.Symbol, shop)), at=utc("09:59"))
        s.commit()
        o1, o2 = o1.id, o2.id
    real, calls = live.run_minute, []

    def flaky(s, account_id, **kw):
        calls.append((account_id, kw["minute"]))
        real(s, account_id, **kw)  # does the work, then fails
        if account_id == a1:
            raise RuntimeError("boom")

    monkeypatch.setattr(live, "run_minute", flaky)
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "10:00", [100] * 4)})
    clock = Clock("10:02")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # 10:00, 10:01
    clock.set("10:03")
    loop.tick()  # 10:02 only: the failed minutes aren't retried
    assert calls == [(a, utc(t)) for t in ("10:00", "10:01", "10:02") for a in (a1, a2)]
    with sf() as s:
        assert s.get(DayOrder, o1).status == "PENDING"  # a1's fills rolled back
        assert s.get(DayOrder, o2).status == "FILLED"
        data = [(e.account_id, e.text) for e in s.scalars(
            select(DayEvent).where(DayEvent.kind == "DATA"))]
        assert data == [(a1, "Couldn't process SHOP at 10:00 for Day 0: boom")]
        assert live.load_progress(s, MON).through[shop] == utc("10:02")


def test_each_stock_keeps_its_first_source_for_the_day(sf):
    (shop, ry), _, _ = setup_watch(sf, ("SHOP", "RY"))
    shop_bars = series(MON, "10:00", [100] * 5)
    ibkr = FakeIntraday(name="ibkr", bars={("SHOP", MON): shop_bars})
    yahoo = FakeIntraday(name="yahoo", bars={("SHOP", MON): shop_bars,
                                             ("RY", MON): series(MON, "10:00", [50] * 5)})
    clock = Clock("10:01")
    loop = DayLive(sf, [ibkr, yahoo], clock=clock)
    loop.tick()  # SHOP pinned to ibkr; RY (ibkr has none) to yahoo
    ibkr.bars[("RY", MON)] = series(MON, "10:00", [50] * 5)  # ibkr can serve RY now
    ibkr.fetches.clear()
    clock.set("10:02")
    loop.tick()
    assert ibkr.fetches == [("SHOP", MON)]  # RY stays on yahoo
    ibkr.fail = True
    for t in ("10:03", "10:04"):
        clock.set(t)
        loop.tick()
    ibkr.fail = False
    ibkr.fetches.clear()
    clock.set("10:05")
    loop.tick()
    assert ibkr.fetches == [("SHOP", MON)]  # back to its pinned source first
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA"))]
        assert data == ["SHOP: no prices from ibkr; using yahoo until it is back"]
        p = live.load_progress(s, MON)
        assert p.sources == {shop: "ibkr", ry: "yahoo"} and p.through[shop] == utc("10:04")


def test_a_stock_without_prices_is_noted_once(sf):
    setup_watch(sf, ("SHOP", "RY"))
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "10:00", [100] * 5)})
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock)
    for t in ("10:01", "10:02", "10:03"):
        clock.set(t)
        loop.tick()
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA"))]
    assert data == ["No prices for RY (ibkr: no bars); it is skipped until they return"]


def test_history_backfill_runs_after_the_minutes_within_a_budget(sf):
    rel = {"buy_all": [{"left": {"kind": "indicator", "indicator": "rel_volume",
                                 "params": {"days": 3}},
                        "op": "above", "right": {"kind": "number", "value": 100}}],
           "stop": {"kind": "PCT", "pct": 1}}
    auto_setup(sf, [("SHOP", "CAD", 100.0), ("RY", "CAD", 50.0)], strategy=rel)
    fri = date(2026, 11, 20)
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "10:00", [100] * 5),
                             ("RY", MON): series(MON, "10:00", [50] * 5),
                             ("SHOP", fri): series(fri, "09:30", [99] * 3),
                             ("RY", fri): series(fri, "09:30", [49] * 3)})
    ticks = iter(range(0, 10_000, 25))  # every reading is 25 s later: one step per tick
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock, monotonic=lambda: next(ticks))
    loop.tick()
    days = [date(2026, 11, 20), date(2026, 11, 19), date(2026, 11, 18)]
    assert src.fetches == [("SHOP", MON), ("RY", MON)] + [("SHOP", d) for d in days]
    src.fetches.clear()
    clock.set("10:02")
    loop.tick()
    assert src.fetches == [("SHOP", MON), ("RY", MON)] + [("RY", d) for d in days]
    with sf() as s:
        assert s.scalar(select(IntradayBar.close).where(IntradayBar.ts == utc("09:30", fri))
                        .order_by(IntradayBar.symbol_id).limit(1)) == 99


def test_the_loop_scans_for_an_investing_account_without_any_day_account(sf):
    with sf() as s:
        rsi = create_strategy(s, name="RSI", definition=SEED_RSI_DEF)
        inv = create_account(s, "Invest")
        set_account_strategies(s, inv.id, [rsi.id])
        update_account(s, inv.id, scan_on=True, scan_markets=["US"])
        s.commit()
    src = FakeIntraday(hits={"US": [hit("AAA"), hit("BBB")]})
    DayLive(sf, [src], clock=Clock("09:50")).tick()
    assert src.scans == ["US"] and src.fetches == []  # nothing to trade minute by minute
    with sf() as s:
        assert len(s.scalars(select(DayScan)).all()) == 2


def test_scan_again_for_a_market_needed_later(sf):
    with sf() as s:
        acc = day_account(s, scan=True)  # scans US
        us = scan_strategy(s, name="US")
        set_account_strategies(s, acc.id, [us.id])
        s.commit()
        acc_id = acc.id
    src = FakeIntraday(hits={"US": [hit("AAA")]}, down_hits={"US": [hit("ZZZ")]},  # no CA scanner
                       bars={("AAA", MON): minutes(MON, "09:30", 30)})
    clock = Clock("09:50")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()
    with sf() as s:
        update_account(s, acc_id, scan_markets=["US", "CA"])  # the account now scans CA too
        s.commit()
    for t in ("09:51", "09:52"):
        clock.set(t)
        loop.tick()
    assert src.scans == ["US", "CA"]  # CA tried once; its failure isn't retried every tick
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA"))]
    assert data == [("Morning scan for TSX stocks unavailable (ibkr: no scanner for CA); "
                    "accounts use their watchlists only")]


# --- final review fixes --------------------------------------------------------------------


class FakeIbkrBatch(FakeIntraday):
    """An IBKR-like source fetching a tick's stocks in one batch (one connection)."""

    def __init__(self, bars=None):
        super().__init__(name="ibkr", bars=bars)
        self.batches: list[list[str]] = []
        self.down = False

    def fetch_minutes_many(self, refs, day, bar_minutes=1):
        self.batches.append([r.ticker for r in refs])
        if self.down:
            raise live.SourceUnavailable("ibkr: ConnectionRefusedError: refused")
        return {r: list(self.bars.get((r.ticker, day), [])) for r in refs}


def test_ibkr_stocks_of_a_tick_share_one_connection(sf):
    setup_watch(sf, ("SHOP", "RY", "TD"))
    bars = {(t, MON): series(MON, "10:00", [100] * 5) for t in ("SHOP", "RY", "TD")}
    ibkr = FakeIbkrBatch(bars=bars)
    yahoo = FakeIntraday(name="yahoo", bars=bars)
    clock = Clock("10:03")
    DayLive(sf, [ibkr, yahoo], clock=clock).tick()
    assert ibkr.batches == [["SHOP", "RY", "TD"]]
    assert ibkr.fetches == [] and yahoo.fetches == []


def test_ibkr_down_falls_back_per_stock_with_one_event(sf):
    (_, ry), _, _ = setup_watch(sf, ("SHOP", "RY"))
    bars = {(t, MON): series(MON, "10:00", [100] * 8) for t in ("SHOP", "RY")}
    ibkr = FakeIbkrBatch(bars=bars)
    yahoo = FakeIntraday(name="yahoo", bars=bars)
    clock = Clock("10:01")
    loop = DayLive(sf, [ibkr, yahoo], clock=clock)
    loop.tick()  # both pinned to ibkr
    ibkr.down = True
    for t in ("10:02", "10:03"):
        clock.set(t)
        loop.tick()
    assert ibkr.batches == [["SHOP", "RY"]] * 3  # one connection attempt per tick
    assert ibkr.fetches == []  # never one per stock
    assert yahoo.fetches == [("SHOP", MON), ("RY", MON)] * 2
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")
                                          .order_by(DayEvent.id))]
        assert data == [
            ("No prices from ibkr (ibkr: ConnectionRefusedError: refused); "
             "other sources are used until it is back"),
            "SHOP: no prices from ibkr; using yahoo until it is back",
            "RY: no prices from ibkr; using yahoo until it is back"]
        assert live.load_progress(s, MON).through[ry] == utc("10:02")
    ibkr.down = False
    clock.set("10:04")
    loop.tick()
    ibkr.down = True
    clock.set("10:05")
    loop.tick()
    with sf() as s:
        assert sum(e.text.startswith("No prices from ibkr (") for e in s.scalars(
            select(DayEvent).where(DayEvent.kind == "DATA"))) == 2  # a new outage, a new event


def test_no_write_is_pending_while_sources_are_fetched(sf, engine):
    import sqlite3

    setup_watch(sf, ("SHOP", "RY"))
    shop = series(MON, "10:00", [100] * 5)
    ibkr = FakeIntraday(name="ibkr", bars={("SHOP", MON): shop})
    yahoo = FakeIntraday(name="yahoo", bars={("SHOP", MON): shop,
                                             ("RY", MON): series(MON, "10:00", [50] * 5)})
    clock = Clock("10:01")
    loop = DayLive(sf, [ibkr, yahoo], clock=clock)
    loop.tick()  # SHOP pinned to ibkr, RY to yahoo
    writable = []

    def probe():
        con = sqlite3.connect(engine.url.database, timeout=0.1)
        try:
            con.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                        (f"probe-{len(writable)}", "x"))
            con.commit()
            writable.append(True)
        except sqlite3.OperationalError:
            writable.append(False)
        finally:
            con.close()

    ibkr.on_fetch = yahoo.on_fetch = probe
    ibkr.fail = True  # SHOP switches to yahoo: a DATA event, logged after the fetching
    clock.set("10:02")
    loop.tick()
    assert len(writable) == 3 and all(writable)
    with sf() as s:
        assert [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA"))] == [
            "SHOP: no prices from ibkr; using yahoo until it is back"]


def test_gap_strategy_backfills_the_previous_session_for_its_close(sf):
    gap = {"buy_all": [{"left": {"kind": "indicator", "indicator": "gap_pct"},
                        "op": "above", "right": {"kind": "number", "value": 100}}],
           "stop": {"kind": "PCT", "pct": 1}}
    _, (shop,) = auto_setup(sf, [("SHOP", "CAD", 100.0)], strategy=gap)
    fri = date(2026, 11, 20)
    src = FakeIntraday(bars={("SHOP", MON): series(MON, "10:00", [100] * 5),
                             ("SHOP", fri): series(fri, "15:58", [97, 98])})
    loop = DayLive(sf, [src], clock=Clock("10:01"))
    loop.tick()
    assert src.fetches == [("SHOP", MON), ("SHOP", fri)]
    assert loop._prev_close[shop] == 98


def test_the_loop_skips_a_market_that_already_has_rows_today(sf):
    with sf() as s:
        rsi = create_strategy(s, name="RSI", definition=SEED_RSI_DEF)
        inv = create_account(s, "Invest")
        set_account_strategies(s, inv.id, [rsi.id])
        update_account(s, inv.id, scan_on=True, scan_markets=["US"])
        sym = symbol(s, "ZZZ")
        s.add(DayScan(date=MON, market="US", symbol_id=sym.id, rank=1, gap_pct=1.0,
                      rel_volume=2.0, source="ibkr", reason="r"))
        s.commit()
    src = FakeIntraday(hits={"US": [hit("AAA")]})
    DayLive(sf, [src], clock=Clock("09:50")).tick()
    assert src.scans == []


# --- a midday start: the scan first, the catch-up bounded --------------------------------


def midday_setup(sf, n=6):
    """A scanning DAY account that also watches `n` US stocks through a watchlist."""
    tickers = [f"S{i}" for i in range(n)]
    with sf() as s:
        syms = [symbol(s, t, "USD") for t in tickers]
        watchlist(s, "Day", syms)
        acc = day_account(s, scan=True)
        st = scan_strategy(s)
        set_account_strategies(s, acc.id, [st.id])
        s.commit()
    return tickers


def test_a_midday_start_scans_before_catching_up_on_minute_bars(sf):
    tickers = midday_setup(sf)
    src = FakeIntraday(hits={"US": [hit("AAA")]},
                       bars={(t, MON): minutes(MON, "09:30", 205) for t in tickers})
    scans_at_first_fetch = []
    src.on_fetch = lambda: scans_at_first_fetch.append(len(src.scans))
    DayLive(sf, [src], clock=Clock("12:55")).tick()
    assert src.scans == ["US"]
    assert scans_at_first_fetch and scans_at_first_fetch[0] == 1  # the scan came first


def test_catching_up_hours_of_bars_is_bounded_per_tick(sf):
    tickers = midday_setup(sf)
    src = FakeIntraday(hits={"US": [hit("AAA")]},
                       bars={(t, MON): minutes(MON, "09:30", 205) for t in tickers})
    clock = Clock("12:55")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()
    with sf() as s:
        p = live.load_progress(s, MON)
    done = (p.latest - utc("09:30", MON)) // timedelta(minutes=1) + 1
    assert 0 < done <= live.MAX_MINUTES_PER_TICK < 205
    for _ in range(10):  # the next ticks go on from there
        clock.set("12:55")
        loop.tick()
    with sf() as s:
        assert live.load_progress(s, MON).latest == utc("12:54", MON)


def test_a_late_start_runs_every_minute_before_the_close_sweep(sf, monkeypatch):
    setup_watch(sf)  # SHOP (CAD, closes 16:00)
    src = FakeIntraday(bars={("SHOP", MON): minutes(MON, "09:30", 390)})
    done = []
    sweeps = []
    real_run = live.run_minute
    real_close = live.close_market

    def run(*a, **kw):
        done.append(kw["minute"])
        return real_run(*a, **kw)

    def close(s, acc, ccy, ts):
        sweeps.append((ccy, len(done)))
        return real_close(s, acc, ccy, ts)

    monkeypatch.setattr(live, "run_minute", run)
    monkeypatch.setattr(live, "close_market", close)
    clock = Clock("16:20")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # after the close the cap is off: the whole backlog runs, then the sweep
    assert len(done) == 390
    cad = [n for ccy, n in sweeps if ccy == "CAD"]
    assert cad and all(n >= 390 for n in cad)  # no sweep before the last minute ran


def test_prices_back_counts_the_whole_outage_after_a_capped_catch_up(sf):
    setup_watch(sf)
    src = FakeIntraday(bars={("SHOP", MON): minutes(MON, "10:00", 80)})
    clock = Clock("10:01")
    loop = DayLive(sf, [src], clock=clock)
    loop.tick()  # 10:00
    src.fail = True
    clock.set("10:05")
    loop.tick()
    src.fail = False
    for t in ("11:20", "11:20", "11:20", "11:20"):  # 79 missed minutes, 30 per tick
        clock.set(t)
        loop.tick()
    with sf() as s:
        data = [e.text for e in s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")
                                          .order_by(DayEvent.id))]
    assert data[-1] == ("Prices back; 79 missed minutes (10:01–11:19) processed in order, "
                        "no new buys on them")
    assert sum(t.startswith("Prices back") for t in data) == 1


def test_an_overdue_scan_is_not_run_after_the_market_closed(sf):
    with sf() as s:
        acc = day_account(s, scan=True)
        set_account_strategies(s, acc.id, [scan_strategy(s).id])
        s.commit()
    src = FakeIntraday(hits={"US": [hit("AAA")]})
    clock = Clock("16:20")  # the US session ended at 16:00
    DayLive(sf, [src], clock=clock).tick()
    assert src.scans == []


def test_the_cap_holds_while_another_market_is_still_open(sf):
    """US half day: NYSE closed at 13:00 while the TSX trades on; the CAD backlog stays capped."""
    fri = date(2026, 11, 27)
    with sf() as s:
        us, ca = symbol(s, "AAA", "USD"), symbol(s, "SHOP", "CAD")
        watchlist(s, "Day", [us, ca])
        st = close_above(s, "Above", 1e6, markets=("US", "CA"))
        acc = day_account(s)
        set_account_strategies(s, acc.id, [st.id])
        s.commit()
    src = FakeIntraday(bars={("AAA", fri): minutes(fri, "09:30", 210),
                             ("SHOP", fri): minutes(fri, "09:30", 270)})
    loop = DayLive(sf, [src], clock=Clock("14:05", day=fri))
    loop.tick()
    with sf() as s:
        p = live.load_progress(s, fri)
    done = (p.latest - utc("09:30", fri)) // timedelta(minutes=1) + 1
    assert 0 < done <= live.MAX_MINUTES_PER_TICK  # the US close didn't lift the cap
    assert "USD" not in p.closed  # its leftovers wait, and so does its sweep


def test_a_start_at_1605_finishes_the_backlog_and_sweeps(sf, monkeypatch):
    setup_watch(sf)
    src = FakeIntraday(bars={("SHOP", MON): minutes(MON, "09:30", 390)})
    runs, sweeps = [], []
    real_run, real_close = live.run_minute, live.close_market
    monkeypatch.setattr(live, "run_minute", lambda *a, **kw: (runs.append(1), real_run(*a, **kw))[1])
    monkeypatch.setattr(live, "close_market", lambda s, acc, ccy, ts: (
        sweeps.append((ccy, len(runs))), real_close(s, acc, ccy, ts))[1])
    clock = Clock("16:05")
    loop = DayLive(sf, [src], clock=clock)
    for t in ("16:05", "16:06", "16:07"):
        clock.set(t)
        loop.tick()
    assert len(runs) == 390
    cad = [n for ccy, n in sweeps if ccy == "CAD"]
    assert cad and all(n == 390 for n in cad)
