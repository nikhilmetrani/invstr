"""Investment replays (spec 3): the daily pipeline over stored prices, the rules at start,
buy-and-hold, getting prices, stopping and keeping live data untouched."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from invstr.accounts import create_account, set_account_strategies
from invstr.data.store import store_history
from invstr.data.types import Bar as DataBar
from invstr.day.replay import replay_result
from invstr.db import make_session_factory
from invstr.engine.signals import generate_signals, visible_signals
from invstr.models import (
    Account,
    AccountSnapshot,
    Bar,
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
        s.add(Account(id=1, name="Paper account"))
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
        wl = watchlist(s, "Mine", [a, b, *more])
        st = create_strategy(s, name="Above 100", definition=definition,
                             watchlist_ids=[wl.id])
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
        assert bh["series"][-1] == {"date": END.isoformat(), "return_pct": "10.00"}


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


def test_validation(sf):
    st_id = setup(sf)
    with sf() as s:
        day = create_strategy(s, name="Day", kind="DAY", watchlist_ids=[], definition={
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
        with pytest.raises(ValueError, match="stocks"):
            start_invest_replay(s, st_id, stocks="ALL", today=TODAY)
        day_acc = create_account(s, "Day acc", kind="DAY")
        with pytest.raises(ValueError, match="investing account"):
            start_invest_replay(s, st_id, account_id=day_acc.id, today=TODAY)
        start_invest_replay(s, st_id, cash_usd=Decimal(0), today=TODAY)
        with pytest.raises(ValueError, match=common.ALREADY_RUNNING):
            start_invest_replay(s, st_id, today=TODAY)
