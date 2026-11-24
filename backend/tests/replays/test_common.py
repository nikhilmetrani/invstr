"""Shared replay machinery: the job runner, the replay account and the stock lists."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import create_account, day_settings, unique_account_name
from invstr.db import make_session_factory
from invstr.models import (
    Account,
    AccountStrategy,
    CashEntry,
    DayReplay,
    DayScan,
    Symbol,
    WatchlistItem,
)
from invstr.replays import common
from invstr.strategies import create_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.day.test_orders import symbol
from tests.day.test_scan import watchlist

START = date(2026, 11, 18)


@pytest.fixture
def sf(engine):
    return make_session_factory(engine)


def invest_strategy(s, name="Close above"):
    return create_strategy(s, name=name, definition=SEED_RSI_DEF)


def queued(s, st, **kw):
    acc = create_account(s, unique_account_name(s, "R"), kind="REPLAY")
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=1, start=START, end=START,
                    status="QUEUED", progress=0, message="Waiting to start", source_note="",
                    **kw)
    s.add(rep)
    s.flush()
    return rep


def test_make_replay_account_for_an_investment_strategy(s):
    st = invest_strategy(s)
    src = create_account(s, "Mine", starting_cash_cad=Decimal(1), on=START)
    src.risk_pct, src.commission_per_trade = Decimal("2.5"), Decimal("4.95")
    acc = common.make_replay_account(
        s, strategy=st, start=START, name="Replay: x",
        cash=(("CAD", Decimal(1000)), ("USD", Decimal(0))), settings_account_id=src.id,
        kind="INVESTING")
    assert (acc.kind, acc.auto_trade, acc.name) == ("REPLAY", True, "Replay: x")
    assert (acc.risk_pct, acc.commission_per_trade) == (Decimal("2.5"), Decimal("4.95"))
    assert list(s.scalars(select(AccountStrategy.strategy_id).where(
        AccountStrategy.account_id == acc.id))) == [st.id]
    entries = [(e.currency, e.amount, e.date) for e in s.scalars(
        select(CashEntry).where(CashEntry.account_id == acc.id))]
    assert entries == [("CAD", Decimal("1000.00"), START - timedelta(days=1))]  # no zero deposit


def test_make_replay_account_settings_must_match_the_kind(s):
    st = invest_strategy(s)
    day_acc = create_account(s, "Day", kind="DAY")
    with pytest.raises(ValueError, match="investing account"):
        common.make_replay_account(s, strategy=st, start=START, name="x",
                                   cash=common.START_CASH, settings_account_id=day_acc.id,
                                   kind="INVESTING")
    inv = create_account(s, "Inv")
    with pytest.raises(ValueError, match="day-trading account"):
        common.make_replay_account(s, strategy=st, start=START, name="y",
                                   cash=common.START_CASH, settings_account_id=inv.id,
                                   kind="DAY")


def test_make_replay_account_copies_day_settings(s):
    st = create_strategy(s, name="D", kind="DAY", definition={
        "markets": ["US"], "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                        "op": "above", "right": {"kind": "number", "value": 1}}],
        "stop": {"kind": "PCT", "pct": 1}, "target": {"kind": "PCT", "pct": 1.5}})
    src = create_account(s, "Day", kind="DAY", day_settings={"max_trades_per_day": 3})
    acc = common.make_replay_account(s, strategy=st, start=START, name="z",
                                     cash=common.START_CASH, settings_account_id=src.id,
                                     kind="DAY")
    assert day_settings(s, acc.id).max_trades_per_day == 3


def test_starter_stocks_are_created_once_and_never_watched(s, monkeypatch):
    monkeypatch.setattr(common, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ"),
                                                 ("NEWCA", "CAD", "TSE")])
    ids = common.starter_stocks(s, {"USD"})
    newco = s.scalar(select(Symbol).where(Symbol.ticker == "NEWCO"))
    assert ids == {newco.id}
    assert s.scalar(select(Symbol).where(Symbol.ticker == "NEWCA")) is None
    assert common.starter_stocks(s, {"USD"}) == ids  # created once
    assert s.scalar(select(WatchlistItem).where(WatchlistItem.symbol_id == newco.id)) is None


def test_fixed_stocks_are_the_watchlists_and_the_broader_list(s, monkeypatch):
    monkeypatch.setattr(common, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ"),
                                                 ("NEWCA", "CAD", "TSE")])
    a, b = symbol(s, "AAA", "USD"), symbol(s, "BBB", "CAD")
    one = watchlist(s, "One", [a])
    watchlist(s, "Two", [b])
    rep = DayReplay(watchlists_all=True, watchlist_ids=[], broader=False)
    assert common.fixed_stocks(s, rep, {"USD", "CAD"}) == {a.id, b.id}
    assert common.fixed_stocks(s, rep, {"USD"}) == {a.id}
    rep = DayReplay(watchlists_all=False, watchlist_ids=[one.id], broader=False)
    assert common.fixed_stocks(s, rep, {"USD", "CAD"}) == {a.id}
    rep.broader = True  # the broader list includes the starter list
    got = common.fixed_stocks(s, rep, {"USD", "CAD"})
    newco, newca = (s.scalar(select(Symbol.id).where(Symbol.ticker == t))
                    for t in ("NEWCO", "NEWCA"))
    assert got == {a.id, newco, newca}
    rep = DayReplay(watchlists_all=False, watchlist_ids=[], broader=False)
    assert common.fixed_stocks(s, rep, {"USD", "CAD"}) == set()


def test_scan_pool_is_the_starter_list_past_live_picks_and_the_watchlists(s, monkeypatch):
    monkeypatch.setattr(common, "STARTER_LIST", [("NEWCO", "USD", "NASDAQ")])
    a, picked, other, ca = (symbol(s, "AAA", "USD"), symbol(s, "PICK", "USD"),
                            symbol(s, "OTHER", "USD"), symbol(s, "CAPK", "CAD"))
    one = watchlist(s, "One", [a])
    watchlist(s, "Two", [other])
    for sym, market in ((picked, "US"), (ca, "CA")):
        s.add(DayScan(date=START, market=market, symbol_id=sym.id, rank=1, source="ibkr",
                      reason="x"))
    s.flush()
    rep = DayReplay(watchlists_all=False, watchlist_ids=[one.id], broader=False)
    pool = common.scan_pool(s, rep, {"USD"})
    newco = s.scalar(select(Symbol.id).where(Symbol.ticker == "NEWCO"))
    assert pool == {newco, a.id, picked.id}
    assert common.scan_pool(s, rep, {"CAD"}) == {ca.id}


def test_stock_choice_prefill_mapping_and_validation(s):
    wl = watchlist(s, "One", [])
    src = create_account(s, "Src")
    src.watchlists_all, src.watchlist_ids = False, [wl.id]
    src.scan_on, src.scan_markets, src.scan_top_n = True, ["CA"], 7
    day_src = create_account(s, "Day src", kind="DAY")

    def choice(kind="INVESTING", account=None, stocks=None, markets=("US",), **given):
        return common.stock_choice(s, kind=kind, settings_account_id=account,
                                   strategy_markets=list(markets), given=given, stocks=stocks)

    base = {"watchlists_all": True, "watchlist_ids": [], "broader": False}
    assert choice() == {**base, "scan_on": False, "scan_markets": ["US", "CA"],
                        "scan_top_n": 10}
    assert choice("DAY", markets=("CA",)) == {**base, "scan_on": True, "scan_markets": ["CA"],
                                              "scan_top_n": 20}
    assert choice(account=src.id) == {"watchlists_all": False, "watchlist_ids": [wl.id],
                                      "scan_on": True, "scan_markets": ["CA"],
                                      "scan_top_n": 7, "broader": False}
    # a settings account of the other kind is refused later, by make_replay_account
    assert choice(account=day_src.id)["scan_on"] is False
    # given values win; None means "not given"
    assert choice(account=src.id, scan_on=False, watchlists_all=None)["scan_on"] is False
    assert choice(scan_on=True, scan_markets=["CA", "US"], scan_top_n=50)["scan_markets"] == \
        ["US", "CA"]
    # the old stock lists
    assert choice(stocks="BROADER")["broader"] is True
    assert choice(stocks="STRATEGY")["broader"] is False
    assert choice("DAY", stocks="BROADER")["broader"] is False  # a scan's pool is broad now
    assert choice("DAY", stocks="BROADER", scan_on=False)["broader"] is True
    assert choice(stocks="STRATEGY", broader=True)["broader"] is True
    for bad, match in (({"stocks": "ALL"}, "stocks must be STRATEGY or BROADER"),
                       ({"scan_top_n": 0}, "scan_top_n"), ({"scan_markets": ["XX"]}, "markets"),
                       ({"scan_on": True, "scan_markets": []}, "at least one market"),
                       ({"watchlist_ids": [999]}, "unknown watchlist ids"),
                       ({"broader": "yes"}, "broader must be true or false"),
                       ({"watchlists_all": False}, "no stocks to buy")):
        with pytest.raises(ValueError, match=match):
            choice(**bad)
    assert choice(watchlists_all=False, broader=True)["broader"] is True


def test_run_replay_job_states(sf):
    with sf() as s:
        st = invest_strategy(s)
        done_id = queued(s, st).id
        s.commit()

    def finish(s, rep, progress):
        rep.status, rep.message = "DONE", "ok"
        s.commit()

    common.run_replay_job(sf, done_id, finish)
    with sf() as s:
        rep = s.get(DayReplay, done_id)
        assert (rep.status, rep.message) == ("DONE", "ok") and rep.started_at is not None
        rep.status = "DONE"
        stopping = queued(s, st, stop_requested=True).id
        s.commit()
    common.run_replay_job(sf, stopping, finish)
    with sf() as s:
        assert s.get(DayReplay, stopping).message == "Stopped before it started"
        mid = queued(s, st).id
        s.commit()

    def stop_after_two(s, rep, progress):
        progress.days_done = 2
        raise common.Stopped

    common.run_replay_job(sf, mid, stop_after_two)
    with sf() as s:
        rep = s.get(DayReplay, mid)
        assert (rep.status, rep.message) == (
            "STOPPED", "Stopped after 2 replayed days; prices fetched so far are kept")
        early = queued(s, st).id
        s.commit()

    def stop_early(s, rep, progress):
        raise common.Stopped

    common.run_replay_job(sf, early, stop_early)
    with sf() as s:
        assert s.get(DayReplay, early).message == (
            "Stopped while getting prices; prices fetched so far are kept")
        bad = queued(s, st).id
        s.commit()

    def boom(s, rep, progress):
        rep.message = "half-written"
        raise RuntimeError("boom")

    common.run_replay_job(sf, bad, boom)
    with sf() as s:
        rep = s.get(DayReplay, bad)
        assert (rep.status, rep.message) == ("FAILED", "boom") and rep.finished_at is not None
        assert s.scalar(select(Account.id).where(Account.id == rep.account_id)) is not None


def test_investment_replay_account_without_settings_takes_new_account_defaults(s):
    first = create_account(s, "First")
    first.risk_pct = Decimal("1.5")
    acc = common.make_replay_account(s, strategy=invest_strategy(s), start=START, name="d",
                                     cash=common.START_CASH, settings_account_id=None,
                                     kind="INVESTING")
    assert acc.risk_pct == create_account(s, "Fresh").risk_pct  # not the day test's 0.5%


def test_make_replay_account_strategy_must_match_the_kind(s):
    with pytest.raises(ValueError, match="kind"):
        common.make_replay_account(s, strategy=invest_strategy(s), start=START, name="k",
                                   cash=common.START_CASH, settings_account_id=None,
                                   kind="DAY")


def test_spark_samples_evenly_and_keeps_ends():
    series = [(date(2026, 1, 1) + timedelta(days=i), Decimal(i)) for i in range(200)]
    out = common.spark(series)
    assert len(out) == 60 and out[0] == "0.00" and out[-1] == str(common.pct(Decimal(199)))


def test_spark_short_series():
    assert common.spark([]) == [] and common.spark([(date(2026, 1, 1), Decimal(0))]) == []
