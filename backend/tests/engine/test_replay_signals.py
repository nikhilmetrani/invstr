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
from invstr.strategy.rules import SEED_RSI_DEF, StrategyDef, buy_mask, sell_mask
from tests.fakes import make_bars
from tests.paper.helpers import fx_for, load_bars, strategy, symbol

START = date(2026, 1, 1)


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
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=1, start=d, end=d, status="DONE")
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
