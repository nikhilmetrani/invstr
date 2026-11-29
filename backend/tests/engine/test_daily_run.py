from datetime import date, datetime, time
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from invstr.accounts import create_account, update_account
from invstr.calendar import TORONTO, is_run_day
from invstr.db import make_session_factory
from invstr.engine import daily_run
from invstr.engine.daily_run import RUN_LOCK, RunInProgress, catch_up, days_to_run, run_day
from invstr.models import (
    AccountSnapshot,
    Bar,
    CashEntry,
    DayScan,
    Order,
    Position,
    Run,
    Signal,
    Symbol,
    Trade,
    Watchlist,
    WatchlistItem,
)
from invstr.seed import seed
from tests.fakes import FakeSource, make_bars
from tests.paper.helpers import bar, hold, short

START = date(2026, 9, 1)
FALL = [100 - i for i in range(40)]
ALL_DAYS = [b.date for b in make_bars(START, FALL)]
RUN_DAYS = [d for d in ALL_DAYS if is_run_day(d)]
D_LAST = RUN_DAYS[-1]
MISSED = RUN_DAYS[-6:]  # six trading days the app was down for
DAY0 = RUN_DAYS[-7]  # last OK run before the outage


def _at(d: date, hh: int = 18) -> datetime:
    return datetime.combine(d, time(hh), tzinfo=TORONTO)


def _fx() -> dict[date, Decimal]:
    return {d: Decimal("1.40") for d in ALL_DAYS}


def _world(s, closes=FALL, ticker="AAA", watch=True) -> tuple[Symbol, FakeSource]:
    """Seeded DB (RSI strategy, Main watchlist, 100k CAD) plus one CAD symbol."""
    seed(s, START)
    sym = Symbol(ticker=ticker, currency="CAD", exchange="", name=ticker)
    s.add(sym)
    s.flush()
    if watch:
        wl = s.scalar(select(Watchlist).where(Watchlist.name == "Main"))
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    s.commit()
    src = FakeSource("fake", bars={ticker: make_bars(START, closes)}, fx=_fx())
    return sym, src


def _buy_order(s, sym: Symbol, fill_on: date, shares: int = 100, account_id: int = 1) -> Order:
    o = Order(account_id=account_id, strategy_id=None, symbol_id=sym.id, side="BUY",
              shares=shares, fill_on=fill_on, status="PENDING")
    s.add(o)
    s.commit()
    return o


def _count(s, model) -> int:
    return len(s.scalars(select(model)).all())


@pytest.fixture
def session_factory(engine):
    return make_session_factory(engine)


# --- run_day ------------------------------------------------------------------------------


def test_run_day_end_to_end(s):
    sym, src = _world(s)
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK" and run.market_date == D_LAST and not run.late
    assert run.missing_symbols == [] and run.message == ""
    assert {"symbol": "AAA", "source": "fake"} in run.sources
    assert run.started_at is not None and run.finished_at >= run.started_at
    sig = s.scalar(select(Signal).where(Signal.run_date == D_LAST))
    assert sig.side == "BUY" and sig.symbol_id == sym.id and sig.late is False
    snap = s.get(AccountSnapshot, (1, D_LAST))
    assert snap.total_cad == Decimal("100000.00")
    # committed: visible from a different connection
    assert s.get(Run, run.id) is not None


def test_run_day_processes_each_account(s):
    sym, src = _world(s)
    acc2 = create_account(s, "Second", starting_cash_cad=Decimal(1000), on=START)
    s.commit()
    acc3 = create_account(s, "Empty")
    s.commit()
    o1 = _buy_order(s, sym, D_LAST, shares=10, account_id=1)
    o2 = _buy_order(s, sym, D_LAST, shares=100, account_id=acc2.id)  # cash for 16 @ 61

    run = run_day(s, D_LAST, [src], late=False)

    assert run.status == "OK"
    assert (o1.status, o2.status) == ("FILLED", "FILLED")
    by_acc = {p.account_id: p.shares for p in s.scalars(select(Position))}
    assert by_acc == {1: 10, acc2.id: Decimal(16)}  # 1000 / 61 = 16.39, whole shares
    assert o2.note == "reduced from 100 shares: not enough cash"
    snaps = {x.account_id: x.total_cad for x in s.scalars(select(AccountSnapshot))}
    assert snaps == {1: Decimal("100000.00"), acc2.id: Decimal("1000.00"),
                     acc3.id: Decimal("0.00")}
    assert _count(s, Signal) == 1  # signals once, not per account


def test_run_day_margin_call_and_borrow_fee(s):
    sym, src = _world(s, watch=False)
    pos = short(s, sym, "10", "50", "600.00", on=START)  # D_LAST close 61: 610 >= 600
    s.commit()
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK"
    assert "margin call: AAA (" in run.message
    [o] = s.scalars(select(Order).where(Order.status == "PENDING")).all()
    assert (o.side, o.trigger, o.position_id) == ("COVER", "MARGIN_CALL", pos.id)
    fee = s.scalar(select(CashEntry).where(CashEntry.kind == "BORROW_FEE"))
    assert (fee.date, fee.position_id) == (D_LAST, pos.id) and fee.amount < 0


def test_retried_older_day_places_no_margin_call(s):
    sym, src = _world(s, watch=False)
    short(s, sym, "10", "50", "600.00", on=START)
    s.add(Run(market_date=D_LAST, started_at=datetime(2026, 10, 27), status="OK", late=False,
              missing_symbols=[], message=""))
    s.commit()
    run = run_day(s, RUN_DAYS[-2], [src], late=True)  # close 62: 620 >= 600
    assert run.status == "OK" and "margin call" not in run.message
    assert s.scalar(select(Order).where(Order.status == "PENDING")) is None
    assert s.scalar(select(CashEntry).where(CashEntry.kind == "BORROW_FEE")) is not None


def test_run_day_rejects_non_run_day(s):
    _, src = _world(s)
    with pytest.raises(ValueError):
        run_day(s, date(2026, 10, 24), [src], late=False)  # Saturday


def test_run_day_idempotent(s):  # Review Focus 3
    sym, src = _world(s)
    _buy_order(s, sym, D_LAST)
    first = run_day(s, D_LAST, [src], late=False)
    signals = _count(s, Signal)
    second = run_day(s, D_LAST, [src], late=False)
    assert second.id == first.id
    assert _count(s, Trade) == 1
    assert _count(s, Signal) == signals == 1
    assert _count(s, AccountSnapshot) == 1
    assert _count(s, Run) == 1


def test_partial_when_symbol_missing(s):
    sym, src = _world(s)
    other = Symbol(ticker="BBB", currency="CAD", exchange="", name="BBB")
    s.add(other)
    s.commit()
    src.bars["BBB"] = make_bars(START, FALL)[:-1]  # no bar on D_LAST
    _buy_order(s, sym, D_LAST)
    late_order = _buy_order(s, other, D_LAST)

    run = run_day(s, D_LAST, [src], late=False)

    assert run.status == "PARTIAL" and run.missing_symbols == ["BBB"]
    assert "BBB" in run.message
    trades = s.scalars(select(Trade)).all()
    assert len(trades) == 1 and trades[0].price == Decimal("61.0000")
    assert s.get(Order, late_order.id).status == "PENDING"


def test_partial_day_rerun_fills_late_bar(s):
    sym, src = _world(s)
    other = Symbol(ticker="BBB", currency="CAD", exchange="", name="BBB")
    s.add(other)
    s.commit()
    src.bars["BBB"] = make_bars(START, FALL)[:-1]
    _buy_order(s, sym, D_LAST)
    late_order = _buy_order(s, other, D_LAST)
    assert run_day(s, D_LAST, [src], late=False).status == "PARTIAL"

    src.bars["BBB"] = make_bars(START, FALL)  # the bar arrives
    run = run_day(s, D_LAST, [src], late=False)

    assert run.status == "OK" and run.missing_symbols == []
    assert s.get(Order, late_order.id).status == "FILLED"
    trades = s.scalars(select(Trade).order_by(Trade.id)).all()
    assert len(trades) == 2  # AAA's earlier fill is not repeated
    assert {t.fill_date for t in trades} == {D_LAST}
    assert len({t.position_id for t in trades}) == 2
    assert _count(s, AccountSnapshot) == 1


def test_stale_fx_is_partial(s):
    _, src = _world(s)
    src.fx = {d: r for d, r in _fx().items() if d < D_LAST}
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "PARTIAL"
    assert f"stale FX rate from {RUN_DAYS[-2].isoformat()}" in run.message


def test_failed_run_recorded_and_rolled_back(s):
    sym, _ = _world(s)
    _buy_order(s, sym, D_LAST)
    down = FakeSource("fake", down=True)  # no fx history at all -> ensure_fx raises
    with pytest.raises(RuntimeError, match="no USD/CAD rate"):
        run_day(s, D_LAST, [down], late=False)
    run = s.scalars(select(Run)).one()
    assert run.status == "FAILED" and "no USD/CAD rate" in run.message
    assert run.finished_at is not None
    assert _count(s, Trade) == 0 and _count(s, AccountSnapshot) == 0


def test_failure_after_fills_rolls_back_fills(s, monkeypatch):
    sym, src = _world(s)
    order = _buy_order(s, sym, D_LAST)

    def boom(*a, **k):
        raise RuntimeError("signal engine exploded")

    monkeypatch.setattr(daily_run, "generate_signals", boom)
    with pytest.raises(RuntimeError, match="exploded"):
        run_day(s, D_LAST, [src], late=False)
    assert _count(s, Trade) == 0
    assert s.scalars(select(CashEntry).where(CashEntry.kind == "BUY")).all() == []
    assert s.get(Order, order.id).status == "PENDING"
    assert s.scalars(select(Run)).one().status == "FAILED"

    monkeypatch.undo()
    assert run_day(s, D_LAST, [src], late=False).status == "OK"
    assert _count(s, Trade) == 1


# --- days_to_run / catch_up ---------------------------------------------------------------


def _ok_run(s, d: date) -> None:
    now = datetime(2026, 1, 1)
    s.add(Run(market_date=d, started_at=now, finished_at=now, status="OK", sources=[],
              late=False, missing_symbols=[], message=""))
    s.commit()


def test_days_to_run_window(s):
    assert days_to_run(s, _at(D_LAST)) == [D_LAST]  # never run: latest session only
    _ok_run(s, DAY0)
    assert days_to_run(s, _at(D_LAST)) == MISSED
    assert days_to_run(s, _at(D_LAST, 9)) == MISSED[:-1]  # before 17:00: not complete yet


def test_catch_up_processes_stops_in_date_order(session_factory):  # Review Focus 2
    with session_factory() as s:
        seed(s, START)
        sym = Symbol(ticker="STP", currency="CAD", exchange="", name="STP")
        s.add(sym)
        s.flush()
        hold(s, sym, 100, "50", on=DAY0)  # stop 45
        _ok_run(s, DAY0)
    history = [b for b in make_bars(START, [50.0] * 40) if b.date <= DAY0]
    lows = [bar(MISSED[0], 47.0, low=46.0), bar(MISSED[1], 46.0, low=44.0, close=45.0)]
    lows += [bar(d, 35.0, low=30.0, close=32.0) for d in MISSED[2:]]
    src = FakeSource("fake", bars={"STP": history + lows}, fx=_fx())

    runs = catch_up(session_factory, _at(D_LAST), [src])

    assert [r.market_date for r in runs] == MISSED
    assert all(r.status == "OK" for r in runs)
    with session_factory() as s:
        trades = s.scalars(select(Trade)).all()
        assert len(trades) == 1
        t = trades[0]
        assert (t.reason, t.price, t.fill_date) == ("STOP", Decimal("45.0000"), MISSED[1])
        snaps = s.scalars(select(AccountSnapshot).order_by(AccountSnapshot.date)).all()
        assert [x.date for x in snaps] == MISSED


def test_catch_up_marks_late(session_factory):
    with session_factory() as s:
        _, src = _world(s)
        _ok_run(s, DAY0)
    runs = catch_up(session_factory, _at(D_LAST), [src])
    assert [r.market_date for r in runs] == MISSED
    assert [r.late for r in runs] == [True] * 5 + [False]
    with session_factory() as s:
        first = s.scalar(select(Signal).where(Signal.run_date == MISSED[0]))
        last = s.scalar(select(Signal).where(Signal.run_date == MISSED[-1]))
        assert first.late is True and last.late is False


def test_first_ever_run_only_latest_session(session_factory):
    with session_factory() as s:
        _, src = _world(s)
    runs = catch_up(session_factory, _at(D_LAST), [src])
    assert [(r.market_date, r.late, r.status) for r in runs] == [(D_LAST, False, "OK")]
    assert catch_up(session_factory, _at(D_LAST), [src]) == []  # nothing left to do


class FailOn(FakeSource):
    def __init__(self, *a, fail_on: date, **k):
        super().__init__(*a, **k)
        self.fail_on = fail_on

    def fetch_bars(self, ref, start, end):
        if end == self.fail_on:
            raise RuntimeError(f"boom on {end}")
        return super().fetch_bars(ref, start, end)


def test_catch_up_stops_at_failed_day(session_factory):
    with session_factory() as s:
        sym, ok_src = _world(s)
        _ok_run(s, DAY0)
        _buy_order(s, sym, MISSED[3])  # would fill on a day after the failure
    bad = FailOn("fake", bars=ok_src.bars, fx=_fx(), fail_on=MISSED[2])

    runs = catch_up(session_factory, _at(D_LAST), [bad])

    assert [(r.market_date, r.status) for r in runs] == [
        (MISSED[0], "OK"), (MISSED[1], "OK"), (MISSED[2], "FAILED")]
    assert "boom" in runs[-1].message
    with session_factory() as s:
        assert sorted(r.market_date for r in s.scalars(select(Run))) == [DAY0, *MISSED[:3]]
        assert s.scalar(select(Signal).where(Signal.run_date >= MISSED[2])) is None
        assert _count(s, Trade) == 0
        snaps = s.scalars(select(AccountSnapshot.date).order_by(AccountSnapshot.date)).all()
        assert snaps == MISSED[:2]

    # the next attempt resumes from the failed day, in order
    runs = catch_up(session_factory, _at(D_LAST), [ok_src])
    assert [(r.market_date, r.status) for r in runs] == [(d, "OK") for d in MISSED[2:]]
    with session_factory() as s:
        [t] = s.scalars(select(Trade)).all()
        assert t.fill_date == MISSED[3]


def test_catch_up_backfills_symbols_without_bars(session_factory):  # Important 1a
    with session_factory() as s:
        _, src = _world(s)
    assert [r.status for r in catch_up(session_factory, _at(D_LAST), [src])] == ["OK"]
    with session_factory() as s:  # added after the run: one on a watchlist, one not
        wl = s.scalar(select(Watchlist).where(Watchlist.name == "Main"))
        for t in ("NEW", "LONE"):
            s.add(Symbol(ticker=t, currency="CAD", exchange="", name=t))
        s.flush()
        s.add(WatchlistItem(watchlist_id=wl.id,
                            symbol_id=s.scalar(select(Symbol.id).where(Symbol.ticker == "NEW"))))
        s.commit()
    src.bars["NEW"] = src.bars["LONE"] = make_bars(START, [10.0] * 40)

    assert catch_up(session_factory, _at(D_LAST), [src]) == []  # no outstanding day

    with session_factory() as s:
        for t in ("NEW", "LONE"):
            sid = s.scalar(select(Symbol.id).where(Symbol.ticker == t))
            last = s.scalar(select(func.max(Bar.date)).where(Bar.symbol_id == sid))
            assert last == D_LAST, t


def test_catch_up_skipped_when_locked(session_factory):
    with session_factory() as s:
        _, src = _world(s)
    assert RUN_LOCK.acquire()
    try:
        with pytest.raises(RunInProgress):
            catch_up(session_factory, _at(D_LAST), [src])
        assert RUN_LOCK.locked()
        with session_factory() as s:
            assert _count(s, Run) == 0
    finally:
        RUN_LOCK.release()
    assert len(catch_up(session_factory, _at(D_LAST), [src])) == 1
    assert not RUN_LOCK.locked()


def test_partial_rerun_keeps_on_time_flag(session_factory):
    """A day that first ran on time stays on time when catch-up retries it as PARTIAL."""
    with session_factory() as s:
        _, src = _world(s)
    src.fx = {d: r for d, r in _fx().items() if d < MISSED[-2]}  # stale on the day
    [first] = catch_up(session_factory, _at(MISSED[-2]), [src])
    assert first.status == "PARTIAL" and not first.late
    src.fx = _fx()
    runs = catch_up(session_factory, _at(D_LAST), [src])
    assert [(r.market_date, r.status, r.late) for r in runs] == [
        (MISSED[-2], "OK", False), (D_LAST, "OK", False)]


def _run_row(s, d: date, status: str) -> None:
    now = datetime(2026, 1, 1)
    s.add(Run(market_date=d, started_at=now, finished_at=now, status=status, sources=[],
              late=False, missing_symbols=[], message=""))
    s.commit()


def test_partial_retried_only_within_last_five_run_days(s):
    for d in RUN_DAYS[-10:-1]:
        _run_row(s, d, "OK")
    _run_row(s, RUN_DAYS[-8], "PARTIAL")  # 7 run days before the latest session: settled
    _run_row(s, RUN_DAYS[-4], "PARTIAL")  # 3 run days before: retried
    _run_row(s, RUN_DAYS[-3], "PARTIAL")
    _run_row(s, RUN_DAYS[-3], "OK")  # latest attempt OK: not retried
    assert days_to_run(s, _at(D_LAST)) == [RUN_DAYS[-4], D_LAST]


def test_window_starts_after_latest_partial(s):
    _run_row(s, RUN_DAYS[-12], "OK")
    _run_row(s, RUN_DAYS[-11], "PARTIAL")  # newest OK-or-PARTIAL day anchors the window
    _run_row(s, RUN_DAYS[-10], "FAILED")
    assert days_to_run(s, _at(D_LAST)) == RUN_DAYS[-10:]


def test_only_failed_attempts_start_at_first_attempt(s):
    _run_row(s, RUN_DAYS[-3], "FAILED")
    assert days_to_run(s, _at(D_LAST)) == RUN_DAYS[-3:]


def test_permanently_missing_symbol_does_not_grow_catch_up(session_factory):
    with session_factory() as s:
        _, src = _world(s)
        # USD: NYSE is open every day in the window (TSX closes for Thanksgiving 10-12)
        gone = Symbol(ticker="GONE", currency="USD", exchange="", name="GONE")
        s.add(gone)
        s.flush()
        wl = s.scalar(select(Watchlist).where(Watchlist.name == "Main"))
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=gone.id))
        s.commit()
    sizes = []
    for d in RUN_DAYS[-12:]:
        runs = catch_up(session_factory, _at(d), [src])
        assert [r.market_date for r in runs] == sorted(r.market_date for r in runs)
        assert all(r.status == "PARTIAL" and r.missing_symbols == ["GONE"] for r in runs)
        sizes.append(len(runs))
    assert max(sizes) == 5 and sizes[-1] == 5


def test_later_dated_debit_does_not_fail_usd_fill(s):  # F1
    _world(s)
    usd = Symbol(ticker="UUU", currency="USD", exchange="", name="UUU")
    s.add(usd)
    s.commit()
    src = FakeSource("fake", bars={"AAA": make_bars(START, FALL), "UUU": make_bars(START, FALL)},
                     fx=_fx())
    _buy_order(s, usd, D_LAST)
    # A manual convert dated after D_LAST (made during an outage) used most of the CAD.
    s.add(CashEntry(account_id=1, date=date(2026, 12, 31), currency="CAD", amount=Decimal("-99000.00"),
                    kind="FX_CONVERT"))
    s.commit()

    run = run_day(s, D_LAST, [src], late=False)

    assert run.status == "OK"
    trade = s.scalars(select(Trade)).one()
    assert trade.shares > 0
    cad = sum(e.amount for e in s.scalars(select(CashEntry).where(CashEntry.currency == "CAD")))
    assert cad >= 0


# --- F2: splits ---------------------------------------------------------------------------


def _split_world(s, new_close: float, new_adj: float | None = None, shares: int = 100):
    """`shares` AAA @ 50 (stop 45) held since START; bars flat at 50 cached through the day
    before D_LAST; the source now serves history rewritten to `new_close` / `new_adj`."""
    seed(s, START)
    sym = Symbol(ticker="AAA", currency="CAD", exchange="", name="AAA")
    s.add(sym)
    s.flush()
    pos = hold(s, sym, shares, "50", on=START)
    s.commit()
    n = len(ALL_DAYS)
    old = FakeSource("fake", bars={"AAA": make_bars(START, [50.0] * (n - 1))}, fx=_fx())
    from invstr.data.store import ensure_bars

    ensure_bars(s, sym, RUN_DAYS[-2], [old])
    s.commit()
    adj = [new_adj if new_adj is not None else new_close] * n
    new = FakeSource("fake", bars={"AAA": make_bars(START, [new_close] * n, adj=adj)}, fx=_fx())
    return sym, pos, new


def test_split_adjusts_open_position_and_avoids_false_stop(s):
    _, pos, src = _split_world(s, 25.0)

    run = run_day(s, D_LAST, [src], late=False)

    s.refresh(pos)
    assert (pos.status, pos.shares, pos.avg_cost, pos.stop_price) == (
        "OPEN", 200, Decimal("25.0000"), Decimal("22.5000"))
    assert s.scalars(select(Trade).where(Trade.reason == "STOP")).all() == []
    assert run.status == "OK"
    assert "split AAA 2:1 applied to positions" in run.message


def test_split_keeps_fractional_shares(s):
    _, pos, src = _split_world(s, 50.0 / 1.5, shares=101)  # 3:2

    run = run_day(s, D_LAST, [src], late=False)

    s.refresh(pos)
    assert (pos.shares, pos.avg_cost, pos.stop_price) == (
        Decimal("151.5"), Decimal("33.3333"), Decimal("30.0000"))  # 101 x 3/2, kept exactly
    assert "split AAA 3:2 applied to positions" in run.message


def test_dividend_adjustment_leaves_position_alone(s):
    _, pos, src = _split_world(s, 50.0, new_adj=49.0)

    run = run_day(s, D_LAST, [src], late=False)

    s.refresh(pos)
    assert (pos.shares, pos.avg_cost, pos.stop_price) == (
        100, Decimal("50.0000"), Decimal("45.0000"))
    assert run.status == "OK" and "split" not in run.message


def test_unclean_history_change_flags_and_skips_stops(s):
    _, pos, src = _split_world(s, 37.0)  # ratio 1.351: no clean p/q

    run = run_day(s, D_LAST, [src], late=False)

    s.refresh(pos)
    assert (pos.status, pos.shares) == ("OPEN", 100)  # low 36 < stop 45, but not stopped
    assert run.status == "PARTIAL"
    assert "price history changed for AAA — check position" in run.message

    # A rerun of the same day (PARTIAL retry) still skips the symbol's stops.
    rerun = run_day(s, D_LAST, [src], late=False)
    s.refresh(pos)
    assert pos.status == "OPEN" and "price history changed for AAA" in rerun.message


# --- M9: IBKR circuit breaker -------------------------------------------------------------


def test_ibkr_breaker_trips_after_three_failures_per_catch_up(session_factory):
    with session_factory() as s:
        _, yahoo = _world(s)
        s.add(Symbol(ticker="BBB", currency="CAD", exchange="", name="BBB"))
        wl = s.scalar(select(Watchlist).where(Watchlist.name == "Main"))
        s.flush()
        s.add(WatchlistItem(watchlist_id=wl.id,
                            symbol_id=s.scalar(select(Symbol.id).where(Symbol.ticker == "BBB"))))
        s.commit()
        _ok_run(s, DAY0)
    yahoo.bars["BBB"] = make_bars(START, FALL)
    ibkr = FakeSource("ibkr", down=True)

    runs = catch_up(session_factory, _at(D_LAST), [ibkr, yahoo])

    assert [r.status for r in runs] == ["OK"] * len(MISSED)
    assert len(ibkr.calls) == 3  # FX + AAA + BBB on the first day, then never again
    assert all("IBKR unavailable, used fallback" in r.message for r in runs)
    assert all({"symbol": "AAA", "source": "fake"} in r.sources for r in runs)

    # A new catch-up starts with a fresh breaker.
    ibkr.calls.clear()
    with session_factory() as s:
        s.execute(Run.__table__.delete().where(Run.market_date == D_LAST))
        s.commit()
    catch_up(session_factory, _at(D_LAST), [ibkr, yahoo])
    assert [c[0] for c in ibkr.calls] == ["AAA", "BBB"]  # asked again (FX is cached)


def test_ibkr_breaker_resets_on_success():
    from invstr.data.breaker import Breaker
    from invstr.data.types import SourceUnavailable, SymbolRef

    class Flaky(FakeSource):
        def fetch_bars(self, ref, start, end):
            self.calls.append((ref.ticker, start, end))
            if len(self.calls) % 3 == 0:
                return []
            raise SourceUnavailable("flaky")

    inner = Flaky("ibkr")
    b = Breaker(inner)
    for _ in range(9):  # never three failures in a row
        try:
            b.fetch_bars(SymbolRef("X", "CAD"), START, D_LAST)
        except SourceUnavailable:
            pass
    assert len(inner.calls) == 9 and not b.tripped and b.name == "ibkr"


def test_auto_trade_buys_fill_on_the_next_day_of_a_catch_up(s):
    from invstr.accounts import update_account
    sym, src = _world(s)
    update_account(s, 1, auto_trade=True)
    s.commit()
    run1 = run_day(s, RUN_DAYS[-2], [src], late=True)
    order = s.scalar(select(Order).where(Order.symbol_id == sym.id))
    assert order is not None and order.status == "PENDING" and order.fill_on == D_LAST
    assert order.signal_id is not None and run1.status == "OK"
    run_day(s, D_LAST, [src], late=False)
    assert order.status == "FILLED"
    bar_last = s.scalar(select(Bar).where(Bar.symbol_id == sym.id, Bar.date == D_LAST))
    trade = s.scalar(select(Trade))
    assert trade.fill_date == D_LAST and trade.price == Decimal(str(bar_last.open))


def test_auto_trade_off_places_no_orders_in_a_run(s):
    _, src = _world(s)
    run_day(s, D_LAST, [src], late=False)
    assert _count(s, Order) == 0


def test_auto_trade_notes_go_in_the_message_not_the_status(s, monkeypatch):
    monkeypatch.setattr(daily_run, "auto_trade",
                        lambda s, d, *, account_id: ["auto: skipped AAA buy: nope"])
    _, src = _world(s)
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK" and run.message == "auto: skipped AAA buy: nope"


def test_retried_older_day_does_not_auto_trade(s, monkeypatch):
    _, src = _world(s)
    calls = []
    monkeypatch.setattr(daily_run, "auto_trade",
                        lambda s, d, *, account_id: calls.append(d) or [])
    _run_row(s, D_LAST, "PARTIAL")
    run_day(s, RUN_DAYS[-2], [src], late=False)
    assert calls == []
    run_day(s, D_LAST, [src], late=False)
    assert calls == [D_LAST]


def test_plan_notes_go_in_the_message_and_old_day_skips_plans(s, monkeypatch):
    _, src = _world(s)
    calls = []
    monkeypatch.setattr(daily_run, "evaluate_plans",
                        lambda s, d, *, account_id: calls.append(d) or ["plan (Main): X step 1 waits"])
    _run_row(s, D_LAST, "PARTIAL")
    run_day(s, RUN_DAYS[-2], [src], late=False)
    assert calls == []
    run = run_day(s, D_LAST, [src], late=False)
    assert calls == [D_LAST] and run.status == "OK" and "plan (Main)" in run.message


# --- the account's stocks: watchlists and morning scan picks ---------------------------------


def _scan_only(s, *, auto=True):
    """Account 1 buys only its morning scan picks (CA, top 10), auto trading `auto`."""
    update_account(s, 1, watchlists_all=False, watchlist_ids=[], scan_on=True,
                   scan_markets=["CA"], auto_trade=auto)
    s.commit()


def test_a_scan_pick_without_bars_is_fetched_first_then_signalled_and_bought(s):
    _, src = _world(s)  # AAA, on the Main watchlist
    pick = Symbol(ticker="PIK", currency="CAD", exchange="TSE", name="")
    s.add(pick)
    s.flush()
    s.add(DayScan(date=D_LAST, market="CA", symbol_id=pick.id, rank=1, source="ibkr"))
    src.bars["PIK"] = make_bars(START, FALL)
    _scan_only(s)
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK" and run.message == ""
    # the whole history was fetched (the backfill), so the rules could be checked that day
    assert s.scalar(select(func.min(Bar.date)).where(Bar.symbol_id == pick.id)) == START
    buys = {g.symbol_id for g in s.scalars(select(Signal).where(Signal.side == "BUY"))}
    assert buys == {pick.id}  # AAA isn't one of the account's stocks any more
    [order] = s.scalars(select(Order)).all()
    assert (order.symbol_id, order.side, order.status) == (pick.id, "BUY", "PENDING")


def test_a_scan_pick_with_no_prices_is_noted_without_a_partial_run(s):
    _, src = _world(s)
    pick = Symbol(ticker="NOPE", currency="CAD", exchange="TSE", name="")
    s.add(pick)
    s.flush()
    s.add(DayScan(date=D_LAST, market="CA", symbol_id=pick.id, rank=1, source="ibkr"))
    _scan_only(s)
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK" and run.message == "no prices for scan picks: NOPE"


def test_no_stored_scan_buys_from_the_watchlists_only_and_says_so(s):
    sym, src = _world(s)
    update_account(s, 1, scan_on=True, scan_markets=["CA"], auto_trade=True)
    s.commit()
    run = run_day(s, D_LAST, [src], late=False)
    assert run.status == "OK"
    assert run.message == f"No morning scan stored for {D_LAST.isoformat()}; watchlists only"
    [order] = s.scalars(select(Order)).all()
    assert order.symbol_id == sym.id
