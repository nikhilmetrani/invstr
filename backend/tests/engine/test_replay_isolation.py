"""Replay accounts and replay signals stay out of the live run."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import create_account
from invstr.engine.daily_run import _day_symbols
from invstr.engine.signals import _upsert, generate_signals, visible_signals
from invstr.models import (
    Account,
    DayReplay,
    Order,
    Signal,
    SignalAction,
)
from invstr.replays.common import delete_replay
from invstr.strategies import delete_strategy
from tests.engine.test_signals_strategies import RISE, mk, stock, wlist
from tests.paper.helpers import hold, symbol


@pytest.fixture(autouse=True)
def account_one(s):
    s.add(Account(id=1, name="Paper account"))
    s.flush()


def replay_row(s, st, acc, d):
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=1, start=d, end=d,
                    status="DONE")
    s.add(rep)
    s.flush()
    return rep


def test_live_signals_ignore_replay_account_positions(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", RISE, w)
    st = mk(s, "owner")
    rep_acc = create_account(s, "Replay", kind="REPLAY")
    hold(s, sym, 5, "60", strategy_id=st.id, account_id=rep_acc.id)
    assert [g for g in generate_signals(s, d, late=False) if g.side == "SELL"] == []


def test_live_buys_ignore_replay_account_assignments(s):
    """A strategy assigned only to a REPLAY account emits no live BUY signal."""
    from invstr.models import AccountStrategy
    from tests.engine.test_signals_strategies import FALL
    w = wlist(s, "w")
    _, d = stock(s, "AAA", FALL, w)
    st = mk(s, "replayed-only")
    s.query(AccountStrategy).filter_by(account_id=1, strategy_id=st.id).delete()
    rep_acc = create_account(s, "Replay", kind="REPLAY")
    s.add(AccountStrategy(account_id=rep_acc.id, strategy_id=st.id))
    s.flush()
    assert generate_signals(s, d, late=False) == []


def test_daily_fetch_list_ignores_replay_accounts(s):
    sym_open = symbol(s, "OPENR")
    sym_pend = symbol(s, "PENDR")
    st = mk(s, "owner")
    rep_acc = create_account(s, "Replay", kind="REPLAY")
    hold(s, sym_open, 5, "60", strategy_id=st.id, account_id=rep_acc.id)
    s.add(Order(account_id=rep_acc.id, symbol_id=sym_pend.id, side="BUY", shares=Decimal(1),
                status="PENDING", fill_on=date(2026, 11, 20)))
    s.flush()
    assert _day_symbols(s) == []


def test_replay_and_live_signals_coexist_and_stay_apart(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", [100 - i for i in range(40)], w)
    st = mk(s, "buyer")
    rep_acc = create_account(s, "Replay", kind="REPLAY")
    rep = replay_row(s, st, rep_acc, d)
    kw = {"close": Decimal(60), "indicator_value": 1.0, "rank_score": 1.0, "late": False,
          "position_id": None}
    live = _upsert(s, d, st.id, sym.id, "BUY", **kw)
    sim = _upsert(s, d, st.id, sym.id, "BUY", replay_id=rep.id, **kw)
    assert live.id != sim.id and sim.replay_id == rep.id and live.replay_id is None
    assert visible_signals(s, account_id=1, today=d) == [live]
    assert visible_signals(s, account_id=rep_acc.id, today=d, replay_id=rep.id) == [sim]
    # A later live signal for the same key supersedes live ones only.
    nxt = date(2026, 11, 24)
    _upsert(s, nxt, st.id, sym.id, "BUY", **kw)
    s.refresh(live)
    s.refresh(sim)
    assert (live.status, sim.status) == ("SUPERSEDED", "NEW")
    # And a later replay signal leaves live ones alone.
    live2 = s.scalar(select(Signal).where(Signal.run_date == nxt))
    _upsert(s, date(2026, 11, 25), st.id, sym.id, "BUY", replay_id=rep.id, **kw)
    s.refresh(live2)
    s.refresh(sim)
    assert (live2.status, sim.status) == ("NEW", "SUPERSEDED")


def test_deleting_a_replay_removes_its_signals(s):
    w = wlist(s, "w")
    sym, d = stock(s, "AAA", RISE, w)
    st = mk(s, "gone")
    rep_acc = create_account(s, "Replay", kind="REPLAY")
    rep = replay_row(s, st, rep_acc, d)
    sig = _upsert(s, d, st.id, sym.id, "BUY", replay_id=rep.id, close=Decimal(60),
                  indicator_value=1.0, rank_score=1.0, late=False, position_id=None)
    s.add(SignalAction(signal_id=sig.id, account_id=rep_acc.id, status="ACTED"))
    s.add(Order(account_id=rep_acc.id, symbol_id=sym.id, side="BUY", shares=Decimal(1),
                status="FILLED", fill_on=d, signal_id=sig.id))
    s.flush()
    rep_id = rep.id
    delete_replay(s, rep_id)
    assert s.scalars(select(Signal).where(Signal.replay_id == rep_id)).all() == []
    # Strategy deletion with replay signals present also works.
    rep2_acc = create_account(s, "Replay 2", kind="REPLAY")
    rep2 = replay_row(s, st, rep2_acc, d)
    _upsert(s, d, st.id, sym.id, "BUY", replay_id=rep2.id, close=Decimal(60),
            indicator_value=1.0, rank_score=1.0, late=False, position_id=None)
    delete_strategy(s, st.id)
    assert s.scalars(select(Signal)).all() == []

