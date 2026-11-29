"""Replay recent days (spec 3.8): live/replay parity, the source cut, the two-pass universe,
one replay at a time, failures and deletion."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import (
    create_account,
    day_settings,
    delete_account,
    list_accounts,
    set_account_strategies,
    update_account,
)
from invstr.calendar import TORONTO
from invstr.day import replay
from invstr.day.data import MinuteBar
from invstr.day.live import DAY_LOCK, DayLive
from invstr.day.replay import (
    market_picks,
    pass_one,
    replay_day,
    replay_result,
    run_replay,
)
from invstr.day.scan import previous_sessions
from invstr.db import make_session_factory
from invstr.engine.daily_run import RUN_LOCK
from invstr.models import (
    Account,
    AccountSnapshot,
    Bar,
    CashEntry,
    DayDailyBar,
    DayEvent,
    DayOrder,
    DayReplay,
    DayScan,
    FxRate,
    IntradayBar,
    Position,
    Symbol,
    Trade,
    WatchlistItem,
)
from invstr.paper.cash import deposit
from invstr.paper.valuation import fx_on_or_before, snapshot
from invstr.replays import common
from invstr.replays.common import fail_interrupted
from invstr.strategies import create_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.day.test_orders import MON, symbol, utc
from tests.day.test_scan import FakeIntraday, watchlist
from tests.fakes import FakeSource, make_bars

TODAY = MON  # 2026-11-23
DAYS = [date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)]
DEPOSIT_DAY = date(2026, 11, 17)
OUTSIDE_HOURS = datetime(2026, 11, 23, 20, 0, tzinfo=TORONTO)


@pytest.fixture
def sf(engine):
    return make_session_factory(engine)


def bars_of(day, prices, v=1000):
    t0 = utc("09:30", day)
    return [MinuteBar(t0 + timedelta(minutes=i), p, p + 0.1, p - 0.1, p, v)
            for i, p in enumerate(prices)]


UP_THEN_TARGET = [100 + 0.1 * i for i in range(30)] + [102.9 - 0.2 * i for i in range(30)]
UP_THEN_STOP = [100 + 0.1 * i for i in range(15)] + [101.4 - 0.1 * i for i in range(45)]
SLOW_HOLD = [100 + 0.03 * i for i in range(60)]


def fixture_bars():
    paths = {("SHOP", DAYS[0]): UP_THEN_TARGET, ("AAPL", DAYS[0]): UP_THEN_STOP,
             ("SHOP", DAYS[1]): UP_THEN_STOP, ("AAPL", DAYS[1]): SLOW_HOLD,
             ("SHOP", DAYS[2]): SLOW_HOLD, ("AAPL", DAYS[2]): UP_THEN_TARGET}
    return {k: bars_of(k[1], p) for k, p in paths.items()}


def rates(s):
    for i in range(7):
        s.add(FxRate(date=date(2026, 11, 14) + timedelta(days=i), usd_cad=Decimal("1.40"),
                     source="fake"))
    s.flush()


SCANS: dict[int, int] = {}  # strategy id -> top N, for the strategies made here to scan


@pytest.fixture(autouse=True)
def _forget_scans():
    SCANS.clear()


def start_replay(s, strategy_id, **kw):
    """`replay.start_replay`, scanning (with its top N) only for the strategies `day_strategy`
    made with `scan`: the replay's account holds the scan choice, not the strategy."""
    kw.setdefault("scan_on", strategy_id in SCANS)
    if strategy_id in SCANS:
        kw.setdefault("scan_top_n", SCANS[strategy_id])
    return replay.start_replay(s, strategy_id, **kw)


def day_strategy(s, *, scan=False, markets=("CA", "US"), top_n=20, name="Above 101",
                 entry_from="09:35"):
    defn = {"markets": list(markets), "entry_from": entry_from,
            "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                         "right": {"kind": "number", "value": 101}}],
            "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "PCT", "pct": 1.5}}
    st = create_strategy(s, name=name, definition=defn, kind="DAY")
    if scan:
        SCANS[st.id] = top_n
    return st


def setup(sf):
    with sf() as s:
        rates(s)
        shop, aapl = symbol(s, "SHOP", "CAD"), symbol(s, "AAPL", "USD")
        watchlist(s, "Day", [shop, aapl])  # replays buy from every watchlist by default
        st = day_strategy(s)
        s.commit()
        return st.id


def trades_of(s, account_id):
    return [(sym.ticker, t.side, t.shares, t.price, t.fill_date, t.filled_at, t.reason)
            for t, sym in s.execute(
                select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
                .join(Symbol, Symbol.id == Position.symbol_id)
                .where(Position.account_id == account_id).order_by(Trade.filled_at, Trade.id))]


def run(sf, rep_id, sources, **kw):
    kw.setdefault("clock", lambda: OUTSIDE_HOURS)
    kw.setdefault("sleep", lambda secs: None)
    run_replay(sf, rep_id, sources, **kw)


def test_replay_trades_match_the_live_loop_on_the_same_bars(sf):
    st_id = setup(sf)
    bars = fixture_bars()
    src = FakeIntraday(bars=bars)
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY, sources=[src])
        s.commit()
        rep_id, rep_acc = rep.id, rep.account_id
        assert (rep.start, rep.end, rep.status) == (DAYS[0], DAYS[-1], "QUEUED")
    run(sf, rep_id, [src])
    assert {(t, d) for t, d in src.fetches} >= set(bars)

    # The same bars through the live loop on a DAY account with the same cash and settings.
    with sf() as s:
        acc = create_account(s, "Live", kind="DAY", starting_cash_cad=Decimal(25000),
                             on=DEPOSIT_DAY)
        deposit(s, Decimal(25000), DEPOSIT_DAY, account_id=acc.id, currency="USD")
        set_account_strategies(s, acc.id, [st_id])
        update_account(s, acc.id, auto_trade=True, watchlists_all=True, scan_on=False)
        snapshot(s, DEPOSIT_DAY, fx_on_or_before(s, DEPOSIT_DAY), account_id=acc.id)
        s.commit()
        live_acc = acc.id
    now = {"t": OUTSIDE_HOURS}
    loop = DayLive(sf, [FakeIntraday(bars=bars)], clock=lambda: now["t"])
    for day in DAYS:
        for b in bars[("SHOP", day)]:
            now["t"] = (b.ts + timedelta(minutes=1)).replace(tzinfo=UTC)
            loop.tick()
        now["t"] = datetime(day.year, day.month, day.day, 16, 16, tzinfo=TORONTO)
        loop.tick()
        with sf() as s:
            snapshot(s, day, fx_on_or_before(s, day), account_id=live_acc)
            s.commit()

    with sf() as s:
        replayed, lived = trades_of(s, rep_acc), trades_of(s, live_acc)
        assert replayed == lived
        reasons = {t[6] for t in replayed}
        assert {"SIGNAL", "STOP", "TARGET", "CLOSE"} <= reasons
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.progress, rep.source_note) == ("DONE", 100, "")
        assert [x.date for x in s.scalars(select(AccountSnapshot).where(
            AccountSnapshot.account_id == rep_acc).order_by(AccountSnapshot.date))] == [
            DEPOSIT_DAY, *DAYS]

        result = replay_result(s, rep_id)
        buys = sum(1 for t in replayed if t[1] == "BUY")
        assert result["status"] == "DONE" and result["progress"] == 100
        assert result["trades_per_day"] == str((Decimal(buys) / 3).quantize(Decimal("0.01")))
        assert result["win_rate"] is not None and result["return_pct"] is not None
        assert Decimal(result["largest_drop_pct"]) <= 0
        assert [d["date"] for d in result["days"]] == [d.isoformat() for d in DAYS]
        assert sum(d["trades"] for d in result["days"]) == buys
        first_day = replay_day(s, rep_id, DAYS[0])
        assert [(t["ticker"], t["side"]) for t in first_day] == [
            (t[0], t[1]) for t in replayed if t[4] == DAYS[0]]


def test_replay_account_settings_cash_and_name(sf):
    st_id = setup(sf)
    with sf() as s:
        acc = create_account(s, "Mine", kind="DAY", starting_cash_cad=Decimal(1000),
                             on=DEPOSIT_DAY, day_settings={"max_trades_per_day": 3})
        rep = start_replay(s, st_id, days=3, account_id=acc.id, today=TODAY,
                           created_by="claude", reason="try it", watchlists_all=True)
        a = s.get(Account, rep.account_id)
        assert a.kind == "REPLAY" and a.auto_trade
        assert a.name == "Replay: Above 101 2026-11-18–2026-11-20"
        assert day_settings(s, a.id).max_trades_per_day == 3
        entries = sorted((e.currency, e.amount, e.date) for e in s.scalars(
            select(CashEntry).where(CashEntry.account_id == a.id)))
        assert entries == [("CAD", Decimal("25000.00"), DEPOSIT_DAY),
                           ("USD", Decimal("25000.00"), DEPOSIT_DAY)]
        assert (rep.created_by, rep.reason) == ("claude", "try it")
        assert a.id not in [x.id for x in list_accounts(s)]
        rep.status = "DONE"
        again = start_replay(s, st_id, days=3, today=TODAY)
        assert s.get(Account, again.account_id).name == \
            "Replay: Above 101 2026-11-18–2026-11-20 2"


def test_second_replay_refused_while_one_is_queued_or_running(sf):
    st_id = setup(sf)
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY)
        with pytest.raises(ValueError, match="a replay is already running"):
            start_replay(s, st_id, days=3, today=TODAY)
        rep.status = "RUNNING"
        with pytest.raises(ValueError, match="a replay is already running"):
            start_replay(s, st_id, days=3, today=TODAY)


def test_bad_requests_refused(sf):
    st_id = setup(sf)
    with sf() as s:
        invest = create_strategy(s, name="Invest", definition=SEED_RSI_DEF)
        with pytest.raises(ValueError, match="day-trading"):
            start_replay(s, invest.id, today=TODAY)
        for days in (0, 61):
            with pytest.raises(ValueError, match="between 1 and 60"):
                start_replay(s, st_id, days=days, today=TODAY)


def test_yahoo_only_cuts_a_one_minute_replay_to_seven_days(sf):
    st_id = setup(sf)
    with sf() as s:
        rep = start_replay(s, st_id, days=20, today=TODAY,
                           sources=[FakeIntraday(name="yahoo")])
        assert rep.source_note == "Yahoo keeps 7 days of 1-minute prices; replayed 7 of 20 days"
        sessions = previous_sessions("CAD", TODAY, 7)
        assert (rep.days, rep.start, rep.end) == (20, sessions[-1], sessions[0])
        assert replay.replay_days(s.get(replay.Strategy, st_id), TODAY,
                                  [FakeIntraday(name="yahoo")], days=20) == sessions[::-1]


def test_note_says_when_prices_came_from_yahoo(sf):
    st_id = setup(sf)
    ibkr = FakeIntraday(name="ibkr")
    ibkr.max_history_days = lambda bar_minutes: 60
    yahoo = FakeIntraday(name="yahoo", bars=fixture_bars())
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY, sources=[ibkr, yahoo])
        s.commit()
        rep_id = rep.id
        assert rep.source_note == ""
    run(sf, rep_id, [ibkr, yahoo])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE"
        assert rep.source_note == "Prices from Yahoo for some or all stocks (IBKR didn't have them)"


def test_failed_replay_carries_the_error(sf):
    st_id = setup(sf)
    src = FakeIntraday()

    def boom():
        raise RuntimeError("boom")

    src.on_fetch = boom
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [src])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == ("FAILED", "boom")
        assert rep.finished_at is not None


def test_delete_removes_the_replay_ledger_even_when_it_is_the_only_account(sf):
    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY)
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.scalar(select(Trade.id).join(Position).where(Position.account_id == acc))
        common.delete_replay(s, rep_id)
        s.commit()
        assert s.get(DayReplay, rep_id) is None and s.get(Account, acc) is None
        for model in (Position, CashEntry, AccountSnapshot, DayEvent):
            assert s.scalar(select(model).where(model.account_id == acc)) is None
        assert s.scalar(select(Trade.id)) is None


def test_running_replay_cant_be_deleted_and_the_only_real_account_stays(sf):
    st_id = setup(sf)
    with sf() as s:
        real = create_account(s, "Real", starting_cash_cad=Decimal(1), on=DEPOSIT_DAY)
        rep = start_replay(s, st_id, days=3, today=TODAY)
        rep.status = "RUNNING"
        with pytest.raises(ValueError, match="running"):
            common.delete_replay(s, rep.id)
        with pytest.raises(ValueError, match="only account"):
            delete_account(s, real.id)


def test_restart_marks_interrupted_replays_failed(sf):
    st_id = setup(sf)
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY)
        rep.status = "RUNNING"
        s.commit()
        assert fail_interrupted(s) == 1
        s.commit()
        assert (rep.status, rep.message) == ("FAILED", "interrupted by a restart")


# --- the two-pass universe ---------------------------------------------------------------


def daily(rows):
    """(date, open, close, volume) rows, oldest first."""
    return sorted(rows)


def history(day, n=20, close=100.0, volume=1000):
    return [(day - timedelta(days=i + 1), close, close, volume) for i in range(n)]


def test_pass_one_keeps_gappers_and_drops_quiet_stocks():
    d = DAYS[0]
    rows = {
        1: daily(history(d) + [(d, 105.0, 106.0, 3000)]),  # gap 5% x volume 3 = 15
        2: daily(history(d) + [(d, 102.0, 102.0, 2000)]),  # 2% x 2 = 4
        3: daily(history(d) + [(d, 100.0, 100.0, 9000)]),  # no gap: quiet
        4: daily(history(d) + [(d, 95.0, 95.0, 9000)]),  # gap down
        5: daily(history(d) + [(d, 101.0, 101.0, 4000)]),  # 1% x 4 = 4, ties 2 by id
        6: daily(history(d)),  # no bar that day
        7: daily([(d, 110.0, 110.0, 5000)]),  # no previous close
    }
    assert pass_one(rows, d, keep=3) == [1, 2, 5]
    assert pass_one(rows, d, keep=1) == [1]


def test_pass_one_down_ranks_gap_downs():
    d = DAYS[0]
    rows = {
        1: daily(history(d) + [(d, 95.0, 94.0, 3000)]),  # gap -5% x volume 3 = 15
        2: daily(history(d) + [(d, 98.0, 98.0, 2000)]),  # -2% x 2 = 4
        3: daily(history(d) + [(d, 105.0, 105.0, 9000)]),  # gap up: not a loser
        4: daily(history(d) + [(d, 100.0, 100.0, 9000)]),  # no gap
        5: daily(history(d) + [(d, 99.0, 99.0, 4000)]),  # -1% x 4 = 4, ties 2 by id
    }
    assert pass_one(rows, d, keep=3, side="DOWN") == [1, 2, 5]
    assert pass_one(rows, d, keep=3) == [3]  # UP is the default
    currency = dict.fromkeys(rows, "USD")
    assert market_picks(rows, currency, d, ["US"], 1, side="DOWN") == [1]


def store_daily(s, sym, rows):
    for d, o, c, v in rows:
        s.add(Bar(symbol_id=sym.id, date=d, open=o, high=max(o, c), low=min(o, c), close=c,
                  adj_close=c, volume=v, source="fake"))
    s.flush()


def scan_setup(sf, top_n=1, entry_from="09:35"):
    """A use_scan strategy (US, top 1) and candidates from the scanner's history and the
    starter list; GAP gaps up on volume, SLOW gaps less, QUIET doesn't, ON_WL is on the
    strategy's watchlist."""
    d = DAYS[0]
    with sf() as s:
        rates(s)
        syms = {}
        for t, today_row in (("GAP", (d, 105.0, 105.0, 3000)), ("SLOW", (d, 101.0, 101.0, 1500)),
                             ("QUIET", (d, 100.0, 100.0, 1000))):
            sym = Symbol(ticker=t, currency="USD", exchange="NYSE", name="")
            s.add(sym)
            s.flush()
            store_daily(s, sym, history(d) + [today_row])
            syms[t] = sym.id
        on_wl = symbol(s, "ON_WL", "USD")
        watchlist(s, "WL", [on_wl])
        s.add(DayScan(date=date(2026, 11, 2), market="US", symbol_id=syms["GAP"], rank=1,
                      source="ibkr", reason="x"))
        st = day_strategy(s, scan=True, markets=("US",), top_n=top_n, name="Scan",
                          entry_from=entry_from)
        s.commit()
        return st.id, syms


def test_universe_fetches_minutes_only_for_pass_one_survivors(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("SLOW", "USD", "NYSE"), ("QUIET", "USD", "NYSE"),
                                                 ("NEWCO", "USD", "NASDAQ")])
    st_id, _ = scan_setup(sf)
    d = DAYS[0]
    bars = {("GAP", d): bars_of(d, [105] * 10), ("SLOW", d): bars_of(d, [101] * 10, v=50),
            ("QUIET", d): bars_of(d, [100] * 10), ("ON_WL", d): bars_of(d, [100] * 10)}
    src = FakeIntraday(bars=bars)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1], sources=[src]).id
        s.commit()
    run(sf, rep_id, [src])
    fetched_today = {t for t, day in src.fetches if day == d}
    assert fetched_today == {"GAP", "SLOW", "ON_WL"}  # QUIET and NEWCO (no prices) dropped
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        # the starter ticker without a symbol was created when the replay needed it
        assert s.scalar(select(Symbol).where(Symbol.ticker == "NEWCO")) is not None


def test_daily_prices_for_ranking_go_to_day_daily_bars_never_bars(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ")])
    st_id, _ = scan_setup(sf)
    src = FakeSource("fake", bars={"NEWCO": make_bars(date(2026, 10, 12), [100.0] * 30)})
    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    assert RUN_LOCK.acquire()  # a daily run in progress doesn't hold the replay up
    try:
        run(sf, rep_id, [FakeIntraday()], daily_sources=[src])
    finally:
        RUN_LOCK.release()
    # stocks with enough stored bars aren't fetched; the watchlist stock without any is
    assert [c[0] for c in src.calls] == ["ON_WL", "NEWCO"]
    with sf() as s:
        newco = s.scalar(select(Symbol.id).where(Symbol.ticker == "NEWCO"))
        assert s.scalar(select(Bar.date).where(Bar.symbol_id == newco).limit(1)) is None
        assert s.scalar(select(DayDailyBar.date).where(DayDailyBar.symbol_id == newco)
                        .limit(1)) is not None
        assert s.get(DayReplay, rep_id).status == "DONE"


def test_stored_daily_prices_are_not_fetched_again(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ")])
    st_id, _ = scan_setup(sf)
    bars = {t: make_bars(date(2026, 10, 12), [100.0] * 30) for t in ("NEWCO", "ON_WL")}
    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    run(sf, rep_id, [FakeIntraday()], daily_sources=[FakeSource("fake", bars=bars)])
    again = FakeSource("fake", bars=bars)
    with sf() as s:
        rep2 = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    run(sf, rep2, [FakeIntraday()], daily_sources=[again])
    assert again.calls == []


class BatchDaily:
    """A daily source serving many stocks per call, like Yahoo's batch download."""

    name = "yahoo"

    def __init__(self, rows):
        self.rows = rows
        self.batches: list[list[str]] = []

    def fetch_daily_many(self, refs, start, end):
        self.batches.append([r.ticker for r in refs])
        return {r: [x for x in self.rows.get(r.ticker, []) if start <= x[0] <= end] for r in refs}


def test_daily_prices_come_in_batches_and_fall_back_per_stock(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [(t, "USD", "NYSE") for t in ("NA", "NB", "NC")])
    monkeypatch.setattr(replay, "DAILY_BATCH", 2)
    st_id, _ = scan_setup(sf)
    rows = [(date(2026, 10, 12) + timedelta(days=i), 100.0, 100.0, 1000) for i in range(40)]
    batch = BatchDaily({"NA": rows, "NB": rows})
    single = FakeSource("fake", bars={"NC": make_bars(date(2026, 10, 12), [100.0] * 30)})
    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    run(sf, rep_id, [FakeIntraday()], daily_sources=[batch, single])
    assert batch.batches == [["ON_WL", "NA"], ["NB", "NC"]]
    assert [c[0] for c in single.calls] == ["ON_WL", "NC"]  # only what the batch source lacked
    with sf() as s:
        sources = dict(s.execute(select(Symbol.ticker, DayDailyBar.source).join(
            Symbol, Symbol.id == DayDailyBar.symbol_id)).all())
        assert sources == {"NA": "yahoo", "NB": "yahoo", "NC": "fake"}


def test_gives_way_to_the_live_loop_during_market_hours(sf):
    st_id = setup(sf)
    order = []
    src = FakeIntraday(bars=fixture_bars())
    src.on_fetch = lambda: order.append(("fetch", DAY_LOCK.locked()))

    def sleep(secs):
        order.append(("sleep", secs))
        DAY_LOCK.release()

    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    assert DAY_LOCK.acquire()
    market_hours = datetime(2026, 11, 23, 10, 0, tzinfo=TORONTO)
    run(sf, rep_id, [src], clock=lambda: market_hours, sleep=sleep)
    assert order[0] == ("sleep", 1)
    assert all(not locked for kind, locked in order[1:] if kind == "fetch")
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"


def test_progress_and_message_per_day(sf, monkeypatch):
    st_id = setup(sf)
    seen = []
    real = replay._trade_day

    def spy(s, ctx, day, *args, **kw):
        rep = s.get(DayReplay, ctx.replay_id)
        seen.append((rep.progress, rep.message, rep.step_done, rep.step_total))
        return real(s, ctx, day, *args, **kw)

    monkeypatch.setattr(replay, "_trade_day", spy)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    assert seen == [(70, "Replaying (0 of 3 days)", 0, 3), (80, "Replaying (1 of 3 days)", 1, 3),
                    (90, "Replaying (2 of 3 days)", 2, 3)]


def test_all_prices_are_fetched_before_replaying_with_counts(sf, monkeypatch):
    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    seen = []
    src.on_fetch = lambda: seen.append("fetch")
    real = replay._trade_day
    monkeypatch.setattr(replay, "_trade_day",
                        lambda *a, **kw: (seen.append("trade"), real(*a, **kw))[1])
    counts = []
    real_advance = common.advance
    monkeypatch.setattr(common, "advance", lambda s, rep, done: (
        real_advance(s, rep, done), counts.append(rep.message))[0])
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [src])
    assert seen.index("trade") > max(i for i, x in enumerate(seen) if x == "fetch")
    assert "Getting prices: 1-minute prices (0 of 6 stock-days)" in counts
    assert "Getting prices: 1-minute prices (6 of 6 stock-days)" in counts
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.progress) == ("DONE", 100)


class MultiDay(FakeIntraday):
    """A source that serves several stocks' days per call, like IBKR and Yahoo now do."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls: list[dict] = []

    def fetch_minutes_days(self, wants):
        self.calls.append({r.ticker: list(d) for r, d in wants.items()})
        return {r: {d: self.bars.get((r.ticker, d), []) for d in days} for r, days in wants.items()}


def test_minutes_are_fetched_several_stocks_and_days_per_call(sf, monkeypatch):
    st_id = setup(sf)
    src = MultiDay(bars=fixture_bars())
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [src])
    assert src.calls == [{"SHOP": DAYS, "AAPL": DAYS}]
    assert src.fetches == []  # never day by day
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"


def test_a_source_falls_back_to_the_next_for_the_days_it_lacks(sf):
    st_id = setup(sf)
    bars = fixture_bars()
    first = MultiDay(bars={k: v for k, v in bars.items() if k[1] != DAYS[2]})
    second = FakeIntraday(name="yahoo", bars=bars)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [first, second])
    assert sorted(second.fetches) == [("AAPL", DAYS[2]), ("SHOP", DAYS[2])]
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE" and "Yahoo" in rep.source_note


# --- stopping ------------------------------------------------------------------------------


def test_stop_while_getting_prices_keeps_the_prices_fetched(sf, monkeypatch):
    monkeypatch.setattr(replay, "MINUTE_BATCH", 1)
    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()

    def ask_stop():
        with sf() as other:
            common.stop_replay(other, rep_id)
            other.commit()

    src.on_fetch = ask_stop
    run(sf, rep_id, [src])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == (
            "STOPPED", "Stopped while getting prices; prices fetched so far are kept")
        assert rep.finished_at is not None
        assert len({t for t, _ in src.fetches}) == 1  # the first batch only
        assert s.scalar(select(IntradayBar.ts).limit(1)) is not None
        assert replay_result(s, rep_id)["days"] == []


def test_stop_between_days_keeps_the_replayed_days(sf, monkeypatch):
    st_id = setup(sf)
    real = replay._trade_day
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()

    def stop_after_first(s, ctx, day, *a, **kw):
        if day == DAYS[1]:  # asked as day 2 starts; noticed within its first 30 minutes
            with sf() as other:
                common.stop_replay(other, rep_id)
                other.commit()
        real(s, ctx, day, *a, **kw)

    monkeypatch.setattr(replay, "_trade_day", stop_after_first)
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == (
            "STOPPED", "Stopped after 1 replayed days; prices fetched so far are kept")
        assert [d["date"] for d in replay_result(s, rep_id)["days"]] == [DAYS[0].isoformat()]


def test_stop_in_the_middle_of_a_day(sf, monkeypatch):
    monkeypatch.setattr(replay, "STOP_CHECK_MINUTES", 10)
    st_id = setup(sf)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    calls = []
    real = replay.run_minute

    def minute(s, *a, **kw):
        calls.append(1)
        if len(calls) == 5:
            with sf() as other:
                common.stop_replay(other, rep_id)
                other.commit()
        return real(s, *a, **kw)

    monkeypatch.setattr(replay, "run_minute", minute)
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    assert len(calls) == 10
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "STOPPED"


def test_stop_before_it_starts_and_only_while_busy(sf):
    st_id = setup(sf)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        common.stop_replay(s, rep_id)
        s.commit()
    src = FakeIntraday(bars=fixture_bars())
    run(sf, rep_id, [src])
    assert src.fetches == []
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == ("STOPPED", "Stopped before it started")
        with pytest.raises(ValueError, match="isn't running"):
            common.stop_replay(s, rep_id)
        with pytest.raises(LookupError):
            common.stop_replay(s, 999)
        common.delete_replay(s, rep_id)  # a stopped replay can be deleted


def test_bars_stored_for_reuse(sf):
    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.scalar(select(IntradayBar.ts).limit(1)) is not None
        s.get(DayReplay, rep_id).status = "DONE"
        rep2 = start_replay(s, st_id, days=3, today=TODAY).id
        s.commit()
    again = FakeIntraday(bars=fixture_bars())
    run(sf, rep2, [again])
    assert again.fetches == []


def test_app_start_fails_a_replay_left_running(tmp_path):
    from invstr.api.app import create_app
    from invstr.config import Config

    config = Config(db_path=str(tmp_path / "r.db"), data_sources=["yahoo"])
    app = create_app(config, sources=[], start_jobs=False, clock=lambda: OUTSIDE_HOURS)
    sf = app.state.session_factory
    with sf() as s:
        st = day_strategy(s, name="Any")
        rep = start_replay(s, st.id, days=3, today=TODAY)
        rep.status = "RUNNING"
        s.commit()
        rep_id = rep.id
    app = create_app(config, sources=[], start_jobs=False, clock=lambda: OUTSIDE_HOURS)
    with app.state.session_factory() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == ("FAILED", "interrupted by a restart")


def test_a_paused_strategy_can_be_replayed(sf):
    st_id = setup(sf)
    with sf() as s:
        s.get(replay.Strategy, st_id).active = False  # library day strategies start paused
        rep = start_replay(s, st_id, days=3, today=TODAY)
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    with sf() as s:
        assert any(t[1] == "BUY" for t in trades_of(s, acc))


# --- review fixes --------------------------------------------------------------------------


class CommitCheckingSource(FakeSource):
    """Daily bars; on each fetch, checks from a fresh session that the daily prices of every
    stock fetched before are already committed (no write waits on the network)."""

    def __init__(self, sf, bars):
        super().__init__("fake", bars=bars)
        self.sf = sf
        self.seen_committed: list[tuple[str, bool]] = []

    def fetch_bars(self, ref, start, end):
        with self.sf() as fresh:
            for ticker, _, _ in self.calls:
                sid = fresh.scalar(select(Symbol.id).where(Symbol.ticker == ticker))
                visible = fresh.scalar(select(DayDailyBar.date)
                                       .where(DayDailyBar.symbol_id == sid).limit(1))
                self.seen_committed.append((ticker, visible is not None))
        return super().fetch_bars(ref, start, end)


def test_daily_prices_commit_after_each_batch(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWA", "USD", "NYSE"), ("NEWB", "USD", "NYSE"),
                                                 ("NEWC", "USD", "NYSE")])
    monkeypatch.setattr(replay, "DAILY_BATCH", 1)
    st_id, _ = scan_setup(sf)
    closes = [100.0] * 30
    src = CommitCheckingSource(sf, {t: make_bars(date(2026, 10, 12), closes)
                                    for t in ("NEWA", "NEWB", "NEWC")})
    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    run(sf, rep_id, [FakeIntraday()], daily_sources=[src])
    assert [c[0] for c in src.calls] == ["ON_WL", "NEWA", "NEWB", "NEWC"]
    # ON_WL has no daily prices anywhere, so nothing of it is ever visible
    assert [x for x in src.seen_committed if x[0] != "ON_WL"] == [
        ("NEWA", True), ("NEWA", True), ("NEWB", True)]
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"


def test_daily_bars_give_way_to_the_live_loop(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWA", "USD", "NYSE")])
    st_id, _ = scan_setup(sf)
    order = []
    src = FakeSource("fake")
    real = src.fetch_bars
    src.fetch_bars = lambda ref, a, b: (order.append(("fetch", DAY_LOCK.locked())),
                                        real(ref, a, b))[1]

    def sleep(secs):
        order.append(("sleep", secs))
        DAY_LOCK.release()

    with sf() as s:
        rep_id = start_replay(s, st_id, days=1, today=DAYS[1]).id
        s.commit()
    assert DAY_LOCK.acquire()
    market_hours = datetime(2026, 11, 23, 10, 0, tzinfo=TORONTO)
    run(sf, rep_id, [FakeIntraday()], daily_sources=[src], clock=lambda: market_hours,
        sleep=sleep)
    assert order[:2] == [("sleep", 1), ("fetch", False)]


def test_scan_picks_trade_only_from_the_scan_time(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [])
    st_id, _ = scan_setup(sf, entry_from="09:30")
    d = DAYS[0]
    src = FakeIntraday(bars={("GAP", d): bars_of(d, [105] * 10)})
    with sf() as s:
        rep = start_replay(s, st_id, days=1, today=DAYS[1], sources=[src])
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [src])
    with sf() as s:
        placed = [o.placed_at for o in s.scalars(select(DayOrder).where(
            DayOrder.account_id == acc, DayOrder.side == "BUY"))]
        assert placed == [utc("09:35", d)]  # the live scan is due at the open + 5 minutes
        assert s.get(DayReplay, rep_id).status == "DONE"


def test_short_strategy_replay_shorts_the_days_gap_downs(sf, monkeypatch):
    """A SHORT strategy's replay ranks the day's stocks in play by gap down: DROP (a loser)
    is the top 1 pick and is shorted; GAP gaps up and is not picked. The replay account may
    short without a settings account."""
    monkeypatch.setattr(replay, "STARTER_LIST", [("DROP", "USD", "NYSE")])
    d = DAYS[0]
    with sf() as s:
        rates(s)
        ids = {}
        for t, row in (("GAP", (d, 105.0, 105.0, 3000)), ("DROP", (d, 95.0, 95.0, 3000))):
            sym = Symbol(ticker=t, currency="USD", exchange="NYSE", name="")
            s.add(sym)
            s.flush()
            store_daily(s, sym, history(d) + [row])
            ids[t] = sym.id
        s.add(DayScan(date=date(2026, 11, 2), market="US", symbol_id=ids["GAP"], rank=1,
                      source="ibkr", reason="x"))
        defn = {"direction": "SHORT", "markets": ["US"], "entry_from": "09:30",
                "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "below",
                             "right": {"kind": "number", "value": 200}}],
                "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "PCT", "pct": 1.5}}
        st = create_strategy(s, name="Short", definition=defn, kind="DAY")
        SCANS[st.id] = 1
        s.commit()
        st_id = st.id
    src = FakeIntraday(bars={("GAP", d): bars_of(d, [105] * 10),
                             ("DROP", d): bars_of(d, [95] * 10)})
    with sf() as s:
        rep = start_replay(s, st_id, days=1, today=DAYS[1], sources=[src])
        s.commit()
        rep_id, acc = rep.id, rep.account_id
        assert s.get(Account, acc).short_enabled
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE", s.get(DayReplay, rep_id).message
        placed = {(o.symbol_id, o.side) for o in s.scalars(select(DayOrder).where(
            DayOrder.account_id == acc, DayOrder.side.in_(("BUY", "SHORT"))))}
        assert placed == {(ids["DROP"], "SHORT")}


def test_stock_without_prices_is_noted_on_the_replay_account(sf):
    st_id = setup(sf)
    bars = {k: v for k, v in fixture_bars().items() if k[0] == "SHOP"}
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY)
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [FakeIntraday(bars=bars)])
    with sf() as s:
        texts = list(s.scalars(select(DayEvent.text).where(
            DayEvent.account_id == acc, DayEvent.kind == "INFO",
            DayEvent.text.like("No prices%")).order_by(DayEvent.id)))
        assert texts == [f"No prices for AAPL on {d.isoformat()} from any source; "
                         f"it is left out of this day" for d in DAYS]


def test_bad_strategy_marks_the_replay_failed(sf):
    st_id = setup(sf)
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY).id
        s.get(replay.Strategy, st_id).definition = {"markets": "nowhere"}
        s.commit()
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "FAILED" and rep.message


def test_missing_rate_fails_the_replay(sf):
    with sf() as s:
        shop = symbol(s, "SHOP", "CAD")
        watchlist(s, "Day", [shop])
        st = day_strategy(s)
        rep = start_replay(s, st.id, days=3, today=TODAY)
        s.commit()
        rep_id = rep.id
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message) == (
            "FAILED", "no USD/CAD rate on or before 2026-11-17")


def test_failure_on_a_later_day_keeps_the_earlier_days(sf, monkeypatch):
    st_id = setup(sf)
    real = replay.run_minute

    def boom_on_day_three(s, account_id, *, minute, **kw):
        if minute.date() == DAYS[2]:
            raise RuntimeError("engine broke")
        return real(s, account_id, minute=minute, **kw)

    monkeypatch.setattr(replay, "run_minute", boom_on_day_three)
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY)
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [FakeIntraday(bars=fixture_bars())])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.message, rep.progress) == ("FAILED", "engine broke", 90)
        assert [x.date for x in s.scalars(select(AccountSnapshot).where(
            AccountSnapshot.account_id == acc).order_by(AccountSnapshot.date))] == [
            DEPOSIT_DAY, DAYS[0], DAYS[1]]
        assert {t[4] for t in trades_of(s, acc)} <= {DAYS[0], DAYS[1]}
        assert trades_of(s, acc)


# --- final review fixes --------------------------------------------------------------------


def test_other_writers_get_in_between_replayed_minutes(sf, engine, monkeypatch):
    """Each replayed minute commits, so another session (busy timeout 0.1 s) can write while
    a replayed day is in progress."""
    import sqlite3

    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY, sources=[src])
        s.commit()
        rep_id = rep.id
    db = engine.url.database
    real = replay.run_minute
    writes = []

    def write_then_run_minute(*a, **kw):
        con = sqlite3.connect(db, timeout=0.1)
        try:
            con.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                        (f"probe-{len(writes)}", "x"))
            con.commit()
            writes.append(True)
        except sqlite3.OperationalError:
            writes.append(False)
        finally:
            con.close()
        return real(*a, **kw)

    monkeypatch.setattr(replay, "run_minute", write_then_run_minute)
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
    assert writes and all(writes)


def test_a_replay_does_not_lock_the_rules_and_the_strategy_can_be_replayed_again(sf):
    from invstr.strategies import is_locked, update_strategy

    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep_id = start_replay(s, st_id, days=3, today=TODAY, sources=[src]).id
        s.commit()
    run(sf, rep_id, [src])
    with sf() as s:
        acc = s.get(DayReplay, rep_id).account_id
        assert trades_of(s, acc)  # the replay traded
        assert not is_locked(s, st_id)
        defn = dict(s.get(replay.Strategy, st_id).definition)
        defn["entry_until"] = "15:00"
        update_strategy(s, st_id, definition=defn)  # tweak...
        rep2 = start_replay(s, st_id, days=3, today=TODAY, sources=[src])  # ...and replay
        s.commit()
        rep2_id = rep2.id
    run(sf, rep2_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep2_id).status == "DONE"


def test_deleting_a_replayed_day_strategy_removes_its_replays(sf):
    from invstr.seed import add_day_strategy_library
    from invstr.strategies import delete_strategy

    st_id = setup(sf)
    src = FakeIntraday(bars=fixture_bars())
    with sf() as s:
        rep = start_replay(s, st_id, days=3, today=TODAY, sources=[src])
        s.commit()
        rep_id, rep_acc = rep.id, rep.account_id
    run(sf, rep_id, [src])
    with sf() as s:
        add_day_strategy_library(s)
        lib = s.scalar(select(replay.Strategy).where(replay.Strategy.name == "ORB + VWAP"))
        lib_rep = start_replay(s, lib.id, days=1, today=TODAY)  # a finished library replay
        lib_rep.status = "DONE"
        lib_rep_acc = lib_rep.account_id
        day_acc = create_account(s, "Day", kind="DAY")
        for sid in (st_id, lib.id):
            s.add(DayEvent(ts=utc("09:40", DAYS[0]), account_id=day_acc.id, strategy_id=sid,
                           kind="SKIP", text="Skipped"))
        s.commit()
        lib_id, day_acc_id = lib.id, day_acc.id
    with sf() as s:
        delete_strategy(s, st_id)
        delete_strategy(s, lib_id)
        s.commit()
    with sf() as s:
        assert s.get(replay.Strategy, st_id) is None and s.get(replay.Strategy, lib_id) is None
        assert s.get(DayReplay, rep_id) is None and s.get(Account, rep_acc) is None
        assert s.get(Account, lib_rep_acc) is None
        assert s.scalars(select(DayReplay)).all() == []
        assert s.scalars(select(Position).where(Position.account_id == rep_acc)).all() == []
        assert list(s.scalars(select(DayEvent.strategy_id).where(
            DayEvent.account_id == day_acc_id))) == [None, None]


def test_a_day_strategy_with_a_filled_day_order_cant_be_deleted(sf):
    from invstr.strategies import StrategyInUse, delete_strategy, is_locked

    st_id = setup(sf)
    with sf() as s:
        acc = create_account(s, "Day", kind="DAY")
        shop = s.scalar(select(Symbol).where(Symbol.ticker == "SHOP"))
        s.add(DayOrder(account_id=acc.id, strategy_id=st_id, symbol_id=shop.id, side="BUY",
                       shares=Decimal(1), order_type="MARKET", status="FILLED",
                       placed_at=utc("09:40", DAYS[0]), fill_after=utc("09:41", DAYS[0]),
                       filled_at=utc("09:41", DAYS[0])))
        s.commit()
        assert is_locked(s, st_id)
        with pytest.raises(StrategyInUse, match="this strategy has traded; archive it instead"):
            delete_strategy(s, st_id)


def test_a_strategy_with_a_running_replay_cant_be_deleted(sf):
    from invstr.strategies import StrategyInUse, delete_strategy

    st_id = setup(sf)
    with sf() as s:
        start_replay(s, st_id, days=3, today=TODAY)
        s.commit()
        with pytest.raises(StrategyInUse, match="replay"):
            delete_strategy(s, st_id)


# --- the stock list -------------------------------------------------------------------------


def test_scan_picks_are_the_top_n_per_market(sf, monkeypatch):
    """Like the live scan: top N of each market, not of both together."""
    monkeypatch.setattr(replay, "STARTER_LIST", [])
    d = DAYS[0]
    with sf() as s:
        rates(s)
        for t, ccy, today_row in (("GAPUS", "USD", (d, 105.0, 105.0, 3000)),
                                  ("SLOWUS", "USD", (d, 101.0, 101.0, 1500)),
                                  ("GAPCA", "CAD", (d, 103.0, 103.0, 2000))):
            sym = symbol(s, t, ccy)
            store_daily(s, sym, history(d) + [today_row])
            s.add(DayScan(date=date(2026, 11, 2), market="US" if ccy == "USD" else "CA",
                          symbol_id=sym.id, rank=1, source="ibkr", reason="x"))
        st = day_strategy(s, markets=("US", "CA"), name="Both", entry_from="09:30")
        s.commit()
        st_id = st.id
    src = FakeIntraday(bars={(t, d): bars_of(d, [105] * 10)
                             for t in ("GAPUS", "SLOWUS", "GAPCA")})
    with sf() as s:
        rep = replay.start_replay(s, st_id, days=1, today=DAYS[1], sources=[src],
                                  watchlists_all=False, scan_on=True,
                                  scan_markets=["US", "CA"], scan_top_n=1)
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        bought = {t[0] for t in trades_of(s, acc) if t[1] == "BUY"}
        assert bought == {"GAPUS", "GAPCA"}  # SLOWUS is second in the US


def test_scan_markets_outside_the_strategys_are_not_ranked(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWCA", "CAD", "TSE")])
    st_id, _ = scan_setup(sf)  # a US strategy
    daily_src = FakeSource("fake", bars={})
    with sf() as s:
        rep = start_replay(s, st_id, days=1, today=DAYS[1], scan_markets=["CA"])
        s.commit()
        rep_id = rep.id
    run(sf, rep_id, [FakeIntraday()], daily_sources=[daily_src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
    assert daily_src.calls == []  # no market to scan: nothing ranked or fetched


def test_default_stock_choice_and_the_old_stock_lists(sf):
    setup(sf)
    choice = ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n",
              "broader")
    with sf() as s:
        st = day_strategy(s, markets=("US",), name="US only")

        def start(**kw):
            rep = replay.start_replay(s, st.id, days=3, today=TODAY, **kw)
            rep.status = "DONE"
            return [getattr(rep, k) for k in choice], rep.stocks

        assert start() == ([True, [], True, ["US"], 20, False], "STRATEGY")
        # BROADER while scanning was the scan's pool, which every scan ranks now
        assert start(stocks="BROADER") == ([True, [], True, ["US"], 20, False], "STRATEGY")
        assert start(stocks="BROADER", scan_on=False) == (
            [True, [], False, ["US"], 20, True], "BROADER")
        assert start(broader=True) == ([True, [], True, ["US"], 20, True], "BROADER")
        with pytest.raises(ValueError, match="^stocks must be STRATEGY or BROADER$"):
            start(stocks="ALL")
        with pytest.raises(ValueError, match="no stocks to buy"):
            start(watchlists_all=False, scan_on=False)
        # the scan only in a market the strategy doesn't trade, and nothing else: nothing to buy
        with pytest.raises(ValueError, match="no stocks to buy.*markets the strategy trades"):
            start(watchlists_all=False, scan_markets=["CA"])
        assert start(scan_markets=["CA"])[1] == "STRATEGY"  # the watchlists still count


def test_non_scan_broader_watches_the_starter_list(sf, monkeypatch):
    monkeypatch.setattr(replay, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ")])
    st_id = setup(sf)
    d = DAYS[0]
    src = FakeIntraday(bars={("NEWCO", d): bars_of(d, UP_THEN_TARGET)})
    with sf() as s:
        rep = start_replay(s, st_id, days=1, today=DAYS[1], sources=[src], stocks="BROADER")
        s.commit()
        rep_id, acc = rep.id, rep.account_id
    run(sf, rep_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        assert ("NEWCO", "BUY") in {(t[0], t[1]) for t in trades_of(s, acc)}
        # the starter stock is never added to a watchlist
        newco = s.scalar(select(Symbol.id).where(Symbol.ticker == "NEWCO"))
        assert s.scalar(select(WatchlistItem).where(WatchlistItem.symbol_id == newco)) is None


def test_the_replay_account_holds_the_stock_choice(sf):
    with sf() as s:
        st = day_strategy(s, markets=("US",))
        wl = watchlist(s, "Picked", [])
        src = create_account(s, "Source", kind="DAY")
        update_account(s, src.id, watchlists_all=False, watchlist_ids=[wl.id], scan_on=False,
                       scan_top_n=7)
        choice = ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n")
        rep = replay.start_replay(s, st.id, days=3, today=TODAY, account_id=src.id)
        acc = s.get(Account, rep.account_id)
        assert [getattr(acc, k) for k in choice] == [False, [wl.id], False, ["US"], 7]
        assert [getattr(rep, k) for k in choice] == [False, [wl.id], False, ["US"], 7]
        assert (rep.stocks, rep.broader) == ("STRATEGY", False)
        rep.status = "DONE"
        rep = replay.start_replay(s, st.id, days=3, today=TODAY)  # no settings account
        acc = s.get(Account, rep.account_id)
        assert [getattr(acc, k) for k in choice] == [True, [], True, ["US"], 20]
        assert [getattr(rep, k) for k in choice] == [True, [], True, ["US"], 20]
        rep.status = "DONE"
        rep = replay.start_replay(s, st.id, days=3, today=TODAY, account_id=src.id,
                                  scan_on=True, scan_top_n=3)
        acc = s.get(Account, rep.account_id)
        assert (acc.scan_on, acc.scan_top_n) == (True, 3)
        rep.status = "DONE"
        with pytest.raises(ValueError, match="scan_top_n"):
            replay.start_replay(s, st.id, days=3, today=TODAY, scan_top_n=0)
