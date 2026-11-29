"""Investment replays (spec 3): the daily pipeline over stored prices, the rules at start,
buy-and-hold, getting prices, stopping and keeping live data untouched."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from invstr.accounts import create_account, set_account_strategies, update_account
from invstr.data.store import store_history
from invstr.data.types import Bar as DataBar
from invstr.day.replay import market_picks, replay_result
from invstr.db import make_session_factory
from invstr.engine.signals import generate_signals, visible_signals
from invstr.models import (
    Account,
    AccountSnapshot,
    Bar,
    CashEntry,
    DayReplay,
    FxRate,
    Order,
    Position,
    Signal,
    Strategy,
    Symbol,
    Trade,
)
from invstr.paper import replay as invest
from invstr.paper.replay import replay_month, run_invest_replay, start_invest_replay
from invstr.replays import common
from invstr.services.strategies import strategy_row
from invstr.strategies import create_strategy, is_locked
from tests.day.test_scan import watchlist
from tests.fakes import FakeSource
from tests.paper.helpers import symbol

TODAY = date(2026, 11, 23)
START, END = date(2026, 10, 23), date(2026, 11, 20)  # one month back
HIST_FROM = date(2025, 1, 6)
OUTSIDE_HOURS = datetime(2026, 11, 23, 23, 0, tzinfo=UTC)
ABOVE_100 = {
    "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                 "right": {"kind": "number", "value": 100}}],
    "sell_any": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "below",
                  "right": {"kind": "number", "value": 90}}],
    "stop_pct": 10,
}


@pytest.fixture
def sf(engine):
    return make_session_factory(engine)


@pytest.fixture(autouse=True)
def account_one(sf):
    """Overrides the paper conftest's (whose open write would lock out other sessions)."""
    with sf() as s:
        s.add(Account(id=1, name="Paper account", watchlists_all=True))
        s.commit()


def weekdays(start=HIST_FROM, end=END):
    d, out = start, []
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = weekdays(START, END)


def history(close_on):
    """Daily bars, open = close = close_on(day), high/low +/- 1."""
    return [DataBar(d, c, c + 1, c - 1, c, c, 1000)
            for d in weekdays() for c in [close_on(d)]]


def step(at, before=95.0, after=105.0):
    return lambda d: after if d >= at else before


def rates(s, rate_on=lambda d: Decimal("1.40")):
    d = START - timedelta(days=15)
    while d <= END:
        s.add(FxRate(date=d, usd_cad=rate_on(d), source="fake"))
        d += timedelta(days=1)
    s.flush()


def setup(sf, *, aaa=None, bbb=lambda d: 95.0, rate_on=None, extra=(),
          definition=ABOVE_100):
    """AAA (CAD) and BBB (USD) with history, rates, a watchlist and the strategy."""
    aaa = aaa or step(DAYS[3])
    with sf() as s:
        rates(s, *(() if rate_on is None else (rate_on,)))
        a, b = symbol(s, "AAA", "CAD"), symbol(s, "BBB", "USD")
        store_history(s, a, history(aaa), "fake")
        store_history(s, b, history(bbb), "fake")
        more = [symbol(s, t, c) for t, c in extra]
        watchlist(s, "Mine", [a, b, *more])
        st = create_strategy(s, name="Above 100", definition=definition)
        s.commit()
        return st.id


def run(sf, st_id, sources=(), **kw):
    with sf() as s:
        rep = start_invest_replay(s, st_id, months=1, today=TODAY, **kw)
        s.commit()
        rep_id = rep.id
    run_invest_replay(sf, rep_id, daily_sources=list(sources) or [FakeSource("none")],
                      clock=lambda: OUTSIDE_HOURS, sleep=lambda _: None)
    return rep_id


def trades(s, account_id):
    return [(sym.ticker, t.side, t.fill_date, t.price, t.reason) for t, sym in s.execute(
        select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == account_id).order_by(Trade.id))]


def test_period_and_account(sf):
    st_id = setup(sf)
    with sf() as s:
        rep = start_invest_replay(s, st_id, months=1, today=TODAY, created_by="claude",
                                  reason="try")
        assert (rep.kind, rep.start, rep.end, rep.months) == ("INVESTING", START, END, 1)
        assert (rep.cash_cad, rep.cash_usd, rep.stocks) == (Decimal(25000), Decimal(25000),
                                                            "STRATEGY")
        assert rep.status == "QUEUED" and rep.days == len(DAYS)
        acc = s.get(Account, rep.account_id)
        assert acc.kind == "REPLAY" and acc.auto_trade
        assert acc.name == "Replay: Above 100 2026-10-23–2026-11-20"


def test_replay_trades_like_the_daily_pipeline(sf):
    st_id = setup(sf)
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert (rep.status, rep.progress) == ("DONE", 100), rep.message
        # the signal on DAYS[3]'s close fills at DAYS[4]'s open
        assert trades(s, rep.account_id) == [
            ("AAA", "BUY", DAYS[4], Decimal("105.0000"), "SIGNAL")]
        pos = s.scalar(select(Position).where(Position.account_id == rep.account_id))
        assert pos.stop_price == Decimal("94.50") and pos.strategy_id == st_id
        snaps = list(s.scalars(select(AccountSnapshot.date).where(
            AccountSnapshot.account_id == rep.account_id).order_by(AccountSnapshot.date)))
        assert snaps == [START - timedelta(days=1), *DAYS]
        sigs = s.scalars(select(Signal).where(Signal.replay_id == rep_id)).all()
        assert sigs and all(g.replay_id == rep_id for g in sigs)
        result = replay_result(s, rep_id)
        assert (result["kind"], result["stocks"], result["months"]) == ("INVESTING",
                                                                       "STRATEGY", 1)
        assert [p["date"] for p in result["series"]] == [d.isoformat() for d in snaps]
        assert result["return_pct"] is not None and result["closed_trades"] == 0
        months = result["months_rows"]
        assert [m["month"] for m in months] == ["2026-10", "2026-11"]
        assert sum(m["trades"] for m in months) == 1
        assert result["trades_per_month"] == "0.50"
        (row,) = replay_month(s, rep_id, "2026-10")
        assert (row["ticker"], row["side"], row["date"]) == ("AAA", "BUY", DAYS[4].isoformat())
        assert replay_month(s, rep_id, "2026-11") == []
        with pytest.raises(ValueError):
            replay_month(s, rep_id, "Oct 2026")


def test_replay_uses_the_rules_it_started_with(sf):
    st_id = setup(sf)
    with sf() as s:
        rep = start_invest_replay(s, st_id, months=1, today=TODAY)
        s.commit()
        rep_id = rep.id
        st = s.get(Strategy, st_id)
        st.definition = {**ABOVE_100, "stop_pct": 5, "buy_all": [
            {"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
             "right": {"kind": "number", "value": 1000}}]}
        s.commit()
    run_invest_replay(sf, rep_id, daily_sources=[FakeSource("none")],
                      clock=lambda: OUTSIDE_HOURS)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert [t[:3] for t in trades(s, rep.account_id)] == [("AAA", "BUY", DAYS[4])]
        pos = s.scalar(select(Position).where(Position.account_id == rep.account_id))
        assert pos.stop_price == Decimal("94.50")  # the original 10%, not the edited 5%


def test_buy_and_hold_line(sf):
    never = {**ABOVE_100, "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                       "op": "above", "right": {"kind": "number",
                                                                "value": 1000}}]}
    # both stocks +10% by the last day
    st_id = setup(sf, aaa=lambda d: 110.0 if d == END else 100.0,
                  bbb=lambda d: 55.0 if d == END else 50.0, definition=never)
    rep_id = run(sf, st_id)
    with sf() as s:
        bh = replay_result(s, rep_id)["buy_and_hold"]
        assert bh["return_pct"] == "10.00" and bh["largest_drop_pct"] == "0.00"
        assert bh["series"][0]["return_pct"] == "0.00"
        assert bh["series"][-1] == {"date": END.isoformat(), "return_pct": "10.00",
                                    "value_cad": "66000.00"}
        assert (bh["gain_cad"], bh["end_value_cad"]) == ("6000.00", "66000.00")


def test_buy_and_hold_converts_usd_at_each_days_rate(sf):
    never = {**ABOVE_100, "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                       "op": "above", "right": {"kind": "number",
                                                                "value": 1000}}]}
    st_id = setup(sf, aaa=lambda d: 100.0, bbb=lambda d: 50.0, definition=never,
                  rate_on=lambda d: Decimal("1.54") if d == END else Decimal("1.40"))
    rep_id = run(sf, st_id)
    with sf() as s:
        result = replay_result(s, rep_id)
        bh = result["buy_and_hold"]
        # C$25,000 + US$25,000 x 1.40 = C$60,000, half in BBB, which gains 10% in CAD
        assert bh["return_pct"] == "5.00"
        assert [p["date"] for p in bh["series"]] == [p["date"] for p in result["series"]]


def test_buy_and_hold_is_stored_at_the_finish_and_list_rows_stay_light(sf, monkeypatch):
    from invstr.services.replays import replay_detail, replay_rows
    st_id = setup(sf)
    rep_id = run(sf, st_id)
    calls = []
    real = invest.buy_and_hold
    monkeypatch.setattr(invest, "buy_and_hold", lambda *a, **k: calls.append(1) or real(*a, **k))
    with sf() as s:
        assert invest.BUY_AND_HOLD in s.get(DayReplay, rep_id).definition
        (row,) = replay_rows(s, "INVESTING")
        assert "series" not in row and set(row["buy_and_hold"]) == {
            "return_pct", "largest_drop_pct", "gain_cad", "end_value_cad"}
        detail = replay_detail(s, rep_id)
        assert detail["series"] and detail["buy_and_hold"]["series"]
        assert detail["buy_and_hold"]["return_pct"] == row["buy_and_hold"]["return_pct"]
    assert calls == []  # read back, never recomputed


def test_running_replay_detail_does_not_compute_buy_and_hold(sf, monkeypatch):
    from invstr.services.replays import replay_detail
    st_id = setup(sf)
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        rep.status = "RUNNING"
        rep.definition = {k: v for k, v in rep.definition.items() if k != invest.BUY_AND_HOLD}
        s.commit()
    calls = []
    monkeypatch.setattr(invest, "buy_and_hold", lambda *a, **k: calls.append(1))
    with sf() as s:
        assert replay_detail(s, rep_id)["buy_and_hold"] is None
    assert calls == []


def test_buy_and_hold_is_stored_when_stopped_with_days(sf, monkeypatch):
    st_id = setup(sf)
    real, n = invest.fill_orders_for, []

    def fill(s, d, fx, *, account_id):
        n.append(d)
        if len(n) == 3:
            s.execute(update(DayReplay).values(stop_requested=True))
        return real(s, d, fx, account_id=account_id)

    monkeypatch.setattr(invest, "fill_orders_for", fill)
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "STOPPED"
        assert len(rep.definition[invest.BUY_AND_HOLD]["series"]) == 4  # start + 3 days


def _as_old(sf, rep_id, status=None):
    """Make a finished replay look like one from before results were stored."""
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        rep.definition = {k: v for k, v in rep.definition.items()
                          if k not in (invest.BUY_AND_HOLD, invest.SIDES)}
        if status:
            rep.status = status
        s.commit()


def test_backfill_stores_results_of_old_finished_replays(sf, monkeypatch):
    st_id = setup(sf)
    old = run(sf, st_id)
    busy = run(sf, st_id)
    _as_old(sf, old)
    _as_old(sf, busy, status="RUNNING")
    assert invest.backfill_finished_results(sf) == 1
    with sf() as s:
        d = s.get(DayReplay, old).definition
        assert d[invest.BUY_AND_HOLD]["gain_cad"] is not None
        assert "moved_in" in d[invest.SIDES]["CAD"]
        assert invest.SIDES not in s.get(DayReplay, busy).definition
    calls = []
    monkeypatch.setattr(invest, "store_buy_and_hold", lambda *a: calls.append(1))
    assert invest.backfill_finished_results(sf) == 0 and calls == []  # nothing left to do


def test_backfill_logs_a_failure_and_goes_on(sf, monkeypatch, caplog):
    st_id = setup(sf)
    first, second = run(sf, st_id), run(sf, st_id)
    _as_old(sf, first)
    _as_old(sf, second)
    real = invest.store_buy_and_hold

    def store(s, rep):
        if rep.id == first:
            raise RuntimeError("boom")
        real(s, rep)

    monkeypatch.setattr(invest, "store_buy_and_hold", store)
    assert invest.backfill_finished_results(sf) == 1
    assert "Could not store the results of replay" in caplog.text


def test_app_start_runs_the_backfill_in_a_thread(tmp_path, monkeypatch):
    import threading

    from fastapi.testclient import TestClient

    from invstr.api import app as app_mod
    from invstr.config import Config
    release, ran, started = threading.Event(), threading.Event(), []

    def slow(_sf):
        started.append(threading.current_thread().name)
        ran.set()
        release.wait(5)
        return 0

    monkeypatch.setattr(invest, "backfill_finished_results", slow)
    monkeypatch.setattr(app_mod, "start_scheduler", lambda *a, **k: None)
    app = app_mod.create_app(Config(db_path=str(tmp_path / "a.db"), data_sources=["yahoo"]),
                             sources=[], start_jobs=True)
    with TestClient(app) as c:  # start-up returns while the backfill is still running
        assert c.get("/api/replays").status_code == 200
        thread = app.state.result_backfill
        assert ran.wait(5) and thread.is_alive() and started == ["replay-results-backfill"]
        release.set()
        thread.join(5)


class BatchSource(FakeSource):
    def __init__(self, name, bars):
        super().__init__(name, bars=bars)
        self.batches = []

    def fetch_bars_many(self, refs, start, end):
        self.batches.append(sorted(r.ticker for r in refs))
        return {r: [b for b in self.bars.get(r.ticker, []) if start <= b.date <= end]
                for r in refs}


def test_broader_list_fetches_history_once_in_batches(sf, monkeypatch):
    monkeypatch.setattr(common, "STARTER_LIST", [("NEW1", "USD", "NYSE"),
                                                 ("NEW2", "USD", "NASDAQ"),
                                                 ("NEW3", "CAD", "TSE")])
    st_id = setup(sf)
    flat = history(lambda d: 50.0)
    src = BatchSource("yahoo", {t: flat for t in ("NEW1", "NEW2", "NEW3")})
    first = run(sf, st_id, [src], stocks="BROADER")
    with sf() as s:
        assert s.get(DayReplay, first).status == "DONE"
        for t in ("NEW1", "NEW2", "NEW3"):
            sid = s.scalar(select(Symbol.id).where(Symbol.ticker == t))
            assert s.scalar(select(func.count()).select_from(Bar).where(
                Bar.symbol_id == sid)) == len(flat)
    assert src.batches == [["NEW1", "NEW2", "NEW3"]] and src.calls == []
    second = run(sf, st_id, [src], stocks="BROADER")
    with sf() as s:
        assert s.get(DayReplay, second).status == "DONE"
    assert len(src.batches) == 1 and src.calls == []


def test_stale_stock_is_brought_up_to_date_and_missing_rates_fetched(sf):
    st_id = setup(sf)
    with sf() as s:
        aaa = s.scalar(select(Symbol.id).where(Symbol.ticker == "AAA"))
        s.execute(Bar.__table__.delete().where(Bar.symbol_id == aaa, Bar.date > DAYS[2]))
        s.execute(FxRate.__table__.delete())
        s.commit()
    fx = {START - timedelta(days=12) + timedelta(days=i): Decimal("1.40") for i in range(45)}
    src = FakeSource("yahoo", bars={"AAA": history(step(DAYS[3]))}, fx=fx)
    rep_id = run(sf, st_id, [src])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert s.scalar(select(func.max(Bar.date)).where(Bar.symbol_id == aaa)) == END
        assert ("FX", START - timedelta(days=10), END) in src.calls
        assert [t[:3] for t in trades(s, rep.account_id)] == [("AAA", "BUY", DAYS[4])]


def test_last_session_is_per_exchange():
    canada_day = date(2026, 7, 1)  # a Wednesday: TSX closed, NYSE open
    assert invest.last_session("CAD", canada_day) == date(2026, 6, 30)
    assert invest.last_session("USD", canada_day) == canada_day
    assert invest.last_session("USD", date(2026, 11, 22)) == date(2026, 11, 20)  # Sunday


def _cut(sf, ticker, after):
    with sf() as s:
        sid = s.scalar(select(Symbol.id).where(Symbol.ticker == ticker))
        s.execute(Bar.__table__.delete().where(Bar.symbol_id == sid, Bar.date > after))
        s.commit()
        return sid


def test_a_stock_one_session_behind_is_stale(sf):
    """Within a few days of the end is not enough: missing sessions are fetched."""
    st_id = setup(sf)
    aaa = _cut(sf, "AAA", DAYS[-3])
    src = BatchSource("yahoo", {"AAA": history(step(DAYS[3]))})
    rep_id = run(sf, st_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        assert s.scalar(select(func.max(Bar.date)).where(Bar.symbol_id == aaa)) == END
    assert src.batches == [["AAA"]]  # BBB has its last session: not fetched


def test_stale_stocks_are_refreshed_in_batches(sf, monkeypatch):
    monkeypatch.setattr(invest, "HISTORY_BATCH", 2)
    st_id = setup(sf, extra=[("CCC", "CAD")])
    with sf() as s:
        ccc = s.scalar(select(Symbol).where(Symbol.ticker == "CCC"))
        store_history(s, ccc, history(lambda d: 70.0), "fake")
        s.commit()
    cut = {t: _cut(sf, t, DAYS[5]) for t in ("AAA", "BBB", "CCC")}
    src = BatchSource("yahoo", {"AAA": history(step(DAYS[3])), "BBB": history(lambda d: 95.0),
                                "CCC": history(lambda d: 70.0)})
    rep_id = run(sf, st_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        for sid in cut.values():
            got = list(s.scalars(select(Bar.date).where(Bar.symbol_id == sid,
                                                        Bar.date >= START).order_by(Bar.date)))
            assert got == DAYS
    assert src.batches == [["AAA", "BBB"], ["CCC"]] and src.calls == []


def test_a_refetch_that_disagrees_with_stored_history_goes_through_ensure_bars(sf):
    st_id = setup(sf, aaa=lambda d: 100.0)
    aaa = _cut(sf, "AAA", DAYS[-3])
    halved = [DataBar(b.date, b.open, b.high, b.low, b.close, b.adj_close / 2, b.volume)
              for b in history(lambda d: 100.0)]  # a dividend-style readjustment
    src = BatchSource("yahoo", {"AAA": halved})
    rep_id = run(sf, st_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        adj = set(s.scalars(select(Bar.adj_close).where(Bar.symbol_id == aaa)))
        assert adj == {50.0}  # history replaced, not just appended
        assert s.scalar(select(func.max(Bar.date)).where(Bar.symbol_id == aaa)) == END
    assert src.batches == [["AAA"]] and src.calls  # ensure_bars fetched it on its own


def test_rate_for_the_starting_snapshot_is_fetched(sf):
    """Rates from the first day on are not enough: the day before needs one too."""
    st_id = setup(sf)
    with sf() as s:
        s.execute(FxRate.__table__.delete().where(FxRate.date < START))
        s.commit()
    fx = {START - timedelta(days=12) + timedelta(days=i): Decimal("1.40") for i in range(45)}
    src = FakeSource("yahoo", fx=fx)
    rep_id = run(sf, st_id, [src])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE", s.get(DayReplay, rep_id).message
    assert ("FX", START - timedelta(days=10), END) in src.calls


def test_fetched_rates_never_overwrite_stored_ones(sf):
    st_id = setup(sf)
    keep = DAYS[5]
    with sf() as s:
        s.execute(FxRate.__table__.delete().where(FxRate.date > DAYS[1], FxRate.date != keep))
        s.commit()
    fx = {START - timedelta(days=12) + timedelta(days=i): Decimal("1.50") for i in range(45)}
    rep_id = run(sf, st_id, [FakeSource("yahoo", fx=fx)])
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        assert s.get(FxRate, keep).usd_cad == Decimal("1.40")  # the daily run's rate stays
        assert s.get(FxRate, DAYS[1]).usd_cad == Decimal("1.40")
        assert s.get(FxRate, END).usd_cad == Decimal("1.50")


def test_stock_without_prices_is_dropped_and_noted(sf):
    st_id = setup(sf, extra=[("ZZZ", "CAD")])
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert rep.source_note == "No prices for ZZZ; left out"


def test_pending_orders_at_the_end_are_cancelled(sf):
    st_id = setup(sf, aaa=step(END), bbb=step(END))
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE"
        assert "2 orders still pending at the end were cancelled" in rep.message
        statuses = s.scalars(select(Order.status).where(Order.account_id == rep.account_id))
        assert sorted(statuses) == ["CANCELLED", "CANCELLED"]


def test_stop_between_days_keeps_days_replayed(sf, monkeypatch):
    st_id = setup(sf)
    real, calls = invest.fill_orders_for, []

    def fill(s, d, fx, *, account_id):
        calls.append(d)
        if len(calls) == 3:
            s.execute(update(DayReplay).values(stop_requested=True))
        return real(s, d, fx, account_id=account_id)

    monkeypatch.setattr(invest, "fill_orders_for", fill)
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "STOPPED"
        assert rep.message.startswith("Stopped after 3 replayed days")
        assert s.scalar(select(func.count()).select_from(AccountSnapshot).where(
            AccountSnapshot.account_id == rep.account_id)) == 4


def test_live_data_untouched(sf):
    st_id = setup(sf)
    with sf() as s:
        set_account_strategies(s, 1, [st_id])
        before = [(g.strategy_id, g.symbol_id, g.side, g.close)
                  for g in generate_signals(s, END, late=False)]
        s.commit()
        visible = [g.id for g in visible_signals(s, account_id=1, today=END)]
        assert before and visible
        row_before = strategy_row(s, s.get(Strategy, st_id), END)
    rep_id = run(sf, st_id)
    with sf() as s:
        assert s.get(DayReplay, rep_id).status == "DONE"
        assert [g.id for g in visible_signals(s, account_id=1, today=END)] == visible
        after = [(g.strategy_id, g.symbol_id, g.side, g.close)
                 for g in generate_signals(s, END, late=False)]
        assert after == before
        assert not is_locked(s, st_id)
        assert s.scalar(select(func.count()).select_from(Signal).where(
            Signal.replay_id.is_(None))) == len(before)
        # The replay left positions and trades, but the strategy card counts live ones only.
        rep_acc = s.get(DayReplay, rep_id).account_id
        pos = s.scalar(select(Position).where(Position.account_id == rep_acc).limit(1))
        assert pos is not None
        s.add(Trade(position_id=pos.id, side="SELL", shares=Decimal(1), price=Decimal(120),
                    currency="CAD", fill_date=END, reason="SIGNAL", realized_pnl=Decimal(5),
                    avg_cost=Decimal(115)))  # a closed replay trade
        s.flush()
        row_after = strategy_row(s, s.get(Strategy, st_id), END)
        assert row_after["stats"] == row_before["stats"]
        assert row_after["open_value_cad"] == row_before["open_value_cad"]


def test_validation(sf):
    st_id = setup(sf)
    with sf() as s:
        day = create_strategy(s, name="Day", kind="DAY", definition={
            "markets": ["US"], "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                            "op": "above",
                                            "right": {"kind": "number", "value": 1}}],
            "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "PCT", "pct": 1.5}})
        with pytest.raises(ValueError, match="only investment strategies can be replayed here"):
            start_invest_replay(s, day.id, today=TODAY)
        for months in (0, 37):
            with pytest.raises(ValueError, match="months must be between 1 and 36"):
                start_invest_replay(s, st_id, months=months, today=TODAY)
        with pytest.raises(ValueError, match="cash"):
            start_invest_replay(s, st_id, cash_cad=Decimal(-1), today=TODAY)
        with pytest.raises(ValueError, match="cash"):
            start_invest_replay(s, st_id, cash_cad=Decimal(0), cash_usd=Decimal(0),
                                today=TODAY)
        for big in (Decimal("1e400"), Decimal(10**9 + 1)):
            with pytest.raises(ValueError, match="at most 1,000,000,000"):
                start_invest_replay(s, st_id, cash_usd=big, today=TODAY)
        with pytest.raises(ValueError, match="stocks"):
            start_invest_replay(s, st_id, stocks="ALL", today=TODAY)
        day_acc = create_account(s, "Day acc", kind="DAY")
        with pytest.raises(ValueError, match="investing account"):
            start_invest_replay(s, st_id, account_id=day_acc.id, today=TODAY)
        start_invest_replay(s, st_id, cash_usd=Decimal(0), today=TODAY)
        with pytest.raises(ValueError, match=common.ALREADY_RUNNING):
            start_invest_replay(s, st_id, today=TODAY)


# --- the stock choice -----------------------------------------------------------------------


def test_with_some_watchlists_it_buys_only_their_stocks(sf):
    st_id = setup(sf, bbb=step(DAYS[3]))  # both AAA and BBB cross 100 on DAYS[3]
    with sf() as s:
        aaa = s.scalar(select(Symbol).where(Symbol.ticker == "AAA"))
        only = watchlist(s, "Only AAA", [aaa])
        s.commit()
        only_id, aaa_id = only.id, aaa.id
    rep_id = run(sf, st_id, watchlists_all=False, watchlist_ids=[only_id])
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert rep.definition[invest.STOCK_IDS] == [aaa_id]
        assert [t[:3] for t in trades(s, rep.account_id)] == [("AAA", "BUY", DAYS[4])]
    rep_id = run(sf, st_id)  # every watchlist
    with sf() as s:
        acc = s.get(DayReplay, rep_id).account_id
        assert sorted(t[:3] for t in trades(s, acc)) == [("AAA", "BUY", DAYS[4]),
                                                          ("BBB", "BUY", DAYS[4])]


def test_the_broader_list_adds_the_starter_list(sf, monkeypatch):
    monkeypatch.setattr(common, "STARTER_LIST", [("NEW1", "USD", "NYSE")])
    st_id = setup(sf)
    with sf() as s:
        rep = start_invest_replay(s, st_id, months=1, today=TODAY, broader=True)
        new1 = s.scalar(select(Symbol.id).where(Symbol.ticker == "NEW1"))
        mine = set(s.scalars(select(Symbol.id).where(Symbol.ticker.in_(["AAA", "BBB"]))))
        assert set(rep.definition[invest.STOCK_IDS]) == mine | {new1}
        assert (rep.broader, rep.stocks, rep.scan_on) == (True, "BROADER", False)


def gapper(gap_on, open_=110.0, volume=5000):
    """Bars at 105 every weekday; on `gap_on` it opens at `open_` on `volume`."""
    return [DataBar(d, open_ if d == gap_on else 105.0, 106.0, 104.0, 105.0, 105.0,
                    volume if d == gap_on else 1000) for d in weekdays()]


def test_with_the_scan_a_days_buys_include_that_days_picks(sf, monkeypatch):
    """GAP gaps up on volume on DAYS[5] only: it is that day's top US pick, so its signal at
    DAYS[5]'s close fills at DAYS[6]'s open; it is above 100 every day but never a pick (so
    never bought) before. MILD gaps less that day: not in the top 1."""
    monkeypatch.setattr(common, "STARTER_LIST", [("GAP", "USD", "NYSE"), ("MILD", "USD", "NYSE")])
    st_id = setup(sf)
    with sf() as s:
        store_history(s, symbol(s, "GAP", "USD"), gapper(DAYS[5]), "fake")
        store_history(s, symbol(s, "MILD", "USD"), gapper(DAYS[5], open_=106.0), "fake")
        s.commit()
    rep_id = run(sf, st_id, scan_on=True, scan_markets=["US"], scan_top_n=1)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert sorted(t[:4] for t in trades(s, rep.account_id)) == [
            ("AAA", "BUY", DAYS[4], Decimal("105.0000")),
            ("GAP", "BUY", DAYS[6], Decimal("105.0000"))]
        gap = s.scalar(select(Symbol.id).where(Symbol.ticker == "GAP"))
        first = s.scalar(select(func.min(Signal.run_date)).where(
            Signal.replay_id == rep_id, Signal.symbol_id == gap))
        assert first == DAYS[5]  # no signal (no pick) before the day it gapped
        # buy-and-hold covers the fixed list only, never the day's picks
        assert gap not in rep.definition[invest.STOCK_IDS]
        assert set(invest.buy_and_hold_holdings(s, rep).shares) == set(
            rep.definition[invest.STOCK_IDS])


def test_scan_picks_of_a_day_read_prices_up_to_that_day_only():
    d1, d2, d3 = DAYS[0], DAYS[1], DAYS[2]
    past = [(d1 - timedelta(days=i + 1), 100.0, 100.0, 1000) for i in range(25)][::-1]
    rows = {1: past + [(d1, 100.0, 100.0, 1000), (d2, 105.0, 105.0, 3000),
                       (d3, 105.0, 105.0, 1000)],
            2: past + [(d1, 100.0, 100.0, 1000), (d2, 100.0, 100.0, 1000),
                       (d3, 150.0, 150.0, 9000)]}
    currency = {1: "USD", 2: "USD"}
    picks = {d: market_picks(rows, currency, d, ["US"], 1) for d in (d1, d2, d3)}
    assert picks == {d1: [], d2: [1], d3: [2]}
    up_to_d2 = {sid: [r for r in rs if r[0] <= d2] for sid, rs in rows.items()}
    assert market_picks(up_to_d2, currency, d2, ["US"], 1) == [1]  # later prices change nothing
    assert market_picks(rows, currency, d2, ["CA"], 1) == []  # only the scanned markets


SHORT_BELOW_100 = {
    "direction": "SHORT",
    "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "crosses_below",
                 "right": {"kind": "number", "value": 100}}],
    "sell_any": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "below",
                  "right": {"kind": "number", "value": 90}}],
    "stop_pct": 10,
}


def falling(d):
    return 105.0 if d < DAYS[3] else 95.0 if d < DAYS[10] else 85.0


def test_invest_replay_runs_short_strategy(sf):
    """AAA falls: shorted at DAYS[4]'s open after crossing below 100, covered at DAYS[11]'s
    open after closing below 90. The account may short without a settings account, pays the
    borrow fee each night held and ends with a positive return."""
    st_id = setup(sf, aaa=falling, bbb=lambda d: 150.0, definition=SHORT_BELOW_100)
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert s.get(Account, rep.account_id).short_enabled
        assert [t[:4] for t in trades(s, rep.account_id)] == [
            ("AAA", "SHORT", DAYS[4], Decimal("95.0000")),
            ("AAA", "COVER", DAYS[11], Decimal("85.0000"))]
        fees = list(s.scalars(select(CashEntry.date).where(
            CashEntry.account_id == rep.account_id, CashEntry.kind == "BORROW_FEE")
            .order_by(CashEntry.date)))
        assert fees == DAYS[4:11]
        result = replay_result(s, rep_id)
        assert Decimal(result["return_pct"]) > 0
        assert sum(m["trades"] for m in result["months_rows"]) == 1  # the short opened once
        cover = next(x for x in common.live_details(
            common.replay_trades(s, rep.account_id), marks=True)["trade_marks"]
            if x["side"] == "COVER")
        assert Decimal(cover["result_pct"]) > 0  # covered below the short price
        (row,) = common.account_positions(s, rep.account_id, day=False, last_day=END)
        assert row["direction"] == "SHORT" and Decimal(row["result_cad"]) > 0
        # buy-and-hold stays long: AAA and BBB bought at the first close
        assert set(invest.buy_and_hold_holdings(s, rep).shares) == set(
            rep.definition[invest.STOCK_IDS])


def test_invest_replay_margin_call_covers_a_short(sf):
    """AAA is shorted at 95, then closes at 150 (at or above its collateral of 142.50): a
    margin call covers it at the next open, as in the daily run."""
    def squeeze(d):
        return 105.0 if d < DAYS[3] else 95.0 if d < DAYS[6] else 150.0
    st_id = setup(sf, aaa=squeeze, bbb=lambda d: 150.0,
                  definition={**SHORT_BELOW_100, "stop_pct": 90})
    rep_id = run(sf, st_id)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        cover = s.scalar(select(Order).where(Order.account_id == rep.account_id,
                                             Order.side == "COVER"))
        assert cover.trigger == "MARGIN_CALL" and cover.status == "FILLED"
        assert [t[:3] for t in trades(s, rep.account_id)][-1] == ("AAA", "COVER", DAYS[7])


def test_short_strategy_scan_picks_rank_gap_downs(sf, monkeypatch):
    """With the scan on, a SHORT strategy's picks are the day's gap downs: DROP opens at 90
    on volume on DAYS[5] (closing at 95, below 100, every day) and is shorted at DAYS[6]'s
    open; GAP gaps up and is never picked."""
    monkeypatch.setattr(common, "STARTER_LIST", [("GAP", "USD", "NYSE"), ("DROP", "USD", "NYSE")])
    below_100 = {**SHORT_BELOW_100, "buy_all": [{**SHORT_BELOW_100["buy_all"][0], "op": "below"}]}
    st_id = setup(sf, aaa=lambda d: 150.0, bbb=lambda d: 150.0, definition=below_100)
    with sf() as s:
        store_history(s, symbol(s, "GAP", "USD"), [
            DataBar(d, 99.0 if d == DAYS[5] else 95.0, 100.0, 94.0, 95.0, 95.0,
                    5000 if d == DAYS[5] else 1000) for d in weekdays()], "fake")
        store_history(s, symbol(s, "DROP", "USD"), [
            DataBar(d, 90.0 if d == DAYS[5] else 95.0, 96.0, 89.0, 95.0, 95.0,
                    3000 if d == DAYS[5] else 1000) for d in weekdays()], "fake")
        s.commit()
    rep_id = run(sf, st_id, watchlist_ids=[], watchlists_all=False, scan_on=True,
                 scan_markets=["US"], scan_top_n=1)
    with sf() as s:
        rep = s.get(DayReplay, rep_id)
        assert rep.status == "DONE", rep.message
        assert trades(s, rep.account_id)[0][:3] == ("DROP", "SHORT", DAYS[6])
        assert {t[0] for t in trades(s, rep.account_id)} == {"DROP"}


def test_settings_account_short_settings_are_copied(sf):
    st_id = setup(sf, definition=SHORT_BELOW_100)
    with sf() as s:
        src = create_account(s, "Shorts", kind="INVESTING")
        update_account(s, src.id, short_enabled=False, short_margin_pct="80",
                       borrow_fee_pct="5", short_stop_pct="15", max_short_pct=None)
        rep = start_invest_replay(s, st_id, months=1, today=TODAY, account_id=src.id)
        acc = s.get(Account, rep.account_id)
        # the settings account's choice wins, even shorting off for a short strategy
        assert (acc.short_enabled, acc.short_margin_pct, acc.borrow_fee_pct,
                acc.short_stop_pct, acc.max_short_pct) == (
            False, Decimal(80), Decimal(5), Decimal(15), None)
        settings = replay_result(s, rep.id)["settings"]
        assert (settings["short_enabled"], settings["short_margin_pct"],
                settings["max_short_pct"]) == (False, "80", None)
