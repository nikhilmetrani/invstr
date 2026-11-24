"""strategy_series matches the live daily check; replay signals trade like live ones."""

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.data.store import get_frame
from invstr.engine.signals import replay_signals, strategy_series, visible_signals
from invstr.models import Account, DayReplay, Order, WatchlistItem
from invstr.paper.autotrade import trade_signals
from invstr.paper.orders import fill_orders_for
from invstr.replays.common import make_replay_account
from invstr.strategy.library import LIBRARY
from invstr.strategy.rules import (
    SEED_RSI_DEF,
    StrategyDef,
    buy_mask,
    operand_series,
    sell_mask,
    strength,
)
from tests.fakes import make_bars
from tests.paper.helpers import fx_for, load_bars, strategy, symbol

START = date(2026, 1, 1)


def _same(a, b):
    a, b = float(a), float(b)
    assert (math.isnan(a) and math.isnan(b)) or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


@pytest.fixture(autouse=True)
def account_one(s):
    s.add(Account(id=1, name="Paper account"))
    s.flush()


def test_strategy_series_matches_the_live_daily_check(s):
    closes = [100 + 20 * math.sin(i / 6) + (i % 7) for i in range(480)]
    sym = symbol(s, "WAV")
    bars = make_bars(START, closes)
    load_bars(s, sym, bars)
    sd = StrategyDef.model_validate(SEED_RSI_DEF)
    series = strategy_series(sd, get_frame(s, sym.id, bars[-1].date, lookback=10_000))
    assert list(series.columns) == ["buy", "sell", "rank", "ind"]
    days = [b.date for b in bars[-30:]]
    flags = set()
    for d in days:
        df = get_frame(s, sym.id, d)
        assert bool(series.loc[d, "buy"]) == bool(buy_mask(sd, df).loc[d])
        assert bool(series.loc[d, "sell"]) == bool(sell_mask(sd, df).loc[d])
        for col, live in (("rank", strength(sd, df)), ("ind", operand_series(sd.buy_all[0].left, df))):
            _same(series.loc[d, col], live.loc[d])
        flags.add((bool(series.loc[d, "buy"]), bool(series.loc[d, "sell"])))
    assert len(flags) > 1  # the window exercises both outcomes


def test_replay_signals_trade_even_when_the_strategy_is_paused(s):
    st = strategy(s, "Paused")
    st.active, st.archived = False, True
    sym = symbol(s, "FALL")
    bars = make_bars(START, [100 - i for i in range(41)])
    load_bars(s, sym, bars)
    d, nxt = bars[-2].date, bars[-1].date
    acc = make_replay_account(s, strategy=st, start=d, name="Replay: t",
                              cash=(("CAD", Decimal(25000)),), settings_account_id=None,
                              kind="INVESTING")
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=1, start=d, end=d, status="DONE", kind="INVESTING")
    s.add(rep)
    s.flush()
    sd = StrategyDef.model_validate(st.definition)
    series = {sym.id: strategy_series(sd, get_frame(s, sym.id, nxt))}
    sigs = replay_signals(s, d, replay_id=rep.id, strategy_id=st.id, sd=sd,
                          account_id=acc.id, series=series)
    assert [(g.side, g.symbol_id, g.replay_id) for g in sigs] == [("BUY", sym.id, rep.id)]
    visible = visible_signals(s, account_id=acc.id, today=d, replay_id=rep.id)
    assert trade_signals(s, d, account_id=acc.id, signals=visible) == []
    (o,) = s.scalars(select(Order).where(Order.account_id == acc.id))
    assert (o.side, o.signal_id) == ("BUY", sigs[0].id)
    fills = fill_orders_for(s, nxt, fx_for(nxt), account_id=acc.id)
    assert len(fills) == 1 and o.status == "FILLED"
    assert not s.scalars(select(WatchlistItem)).all()


def test_strategy_series_matches_live_for_recursive_indicators_over_a_long_history(s):
    closes = [100 + 25 * math.sin(i / 9) + 8 * math.sin(i / 2.3) + i * 0.02 for i in range(1500)]
    sym = symbol(s, "LONG")
    bars = make_bars(date(2020, 1, 1), closes)
    load_bars(s, sym, bars)
    sd = StrategyDef.model_validate(dict(LIBRARY)["EMA crossover 12/26"])
    series = strategy_series(sd, get_frame(s, sym.id, bars[-1].date, lookback=10_000))
    for b in bars[-60:]:
        df = get_frame(s, sym.id, b.date)
        assert bool(series.loc[b.date, "buy"]) == bool(buy_mask(sd, df).loc[b.date])
        assert bool(series.loc[b.date, "sell"]) == bool(sell_mask(sd, df).loc[b.date])
        _same(series.loc[b.date, "rank"], strength(sd, df).loc[b.date])
        _same(series.loc[b.date, "ind"], operand_series(sd.buy_all[0].left, df).loc[b.date])


def test_place_order_refuses_a_day_replay_account_even_when_allowed(s):
    from invstr.paper.orders import OrderRequest, place_order
    st = strategy(s, "Day")
    sym = symbol(s, "DDD")
    bars = make_bars(START, [100] * 5)
    load_bars(s, sym, bars)
    acc = make_replay_account(s, strategy=st, start=bars[2].date, name="Replay: d",
                              cash=(("CAD", Decimal(25000)),), settings_account_id=None,
                              kind="INVESTING")
    s.add(DayReplay(strategy_id=st.id, account_id=acc.id, days=1, start=bars[2].date,
                    end=bars[2].date, status="DONE", kind="DAY"))
    s.flush()
    from datetime import datetime

    from invstr.calendar import RUN_TIME, TORONTO
    now = datetime.combine(bars[2].date, RUN_TIME, tzinfo=TORONTO)
    for allow in (False, True):
        with pytest.raises(ValueError, match="bracket"):
            place_order(s, OrderRequest("BUY", sym.id, Decimal(1)), account_id=acc.id,
                        now=now, allow_replay=allow)
