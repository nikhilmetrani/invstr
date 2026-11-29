from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import unique_account_name
from invstr.models import (
    Account,
    AccountStrategy,
    Order,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Symbol,
)
from invstr.strategies import (
    StrategyInUse,
    StrategyLocked,
    archive_strategy,
    create_strategy,
    delete_strategy,
    duplicate_strategy,
    is_locked,
    restore_strategy,
    update_strategy,
)
from invstr.strategy.rules import SEED_RSI_DEF

D = date(2026, 11, 20)


def make(s, name="A"):
    return create_strategy(s, name=name, definition=deepcopy(SEED_RSI_DEF))


def order(s, st, acc, status, sym=1):
    o = Order(account_id=acc, strategy_id=st.id, symbol_id=sym, side="BUY", shares=Decimal(1),
              fill_on=D, status=status)
    s.add(o)
    s.flush()
    return o


@pytest.fixture
def acc(s):
    s.add(Account(name="Acc"))
    s.add(Symbol(id=1, ticker="AAA", currency="USD"))
    s.flush()
    return s.scalar(select(Account.id).where(Account.name == "Acc"))


def test_create_validates(s):
    st = make(s, "  A  ")
    assert st.name == "A" and st.active and not st.archived
    for bad in ("", "   ", "x" * 61, "A"):
        with pytest.raises(ValueError):
            make(s, bad)
    with pytest.raises(ValueError):
        create_strategy(s, name="B", definition={"buy_all": []})
    with pytest.raises(TypeError):  # strategies have no watchlists: accounts choose stocks
        create_strategy(s, name="B", definition=SEED_RSI_DEF, watchlist_ids=[1])


def test_lock_rules(s, acc):
    st = make(s)
    assert not is_locked(s, st.id)
    order(s, st, acc, "CANCELLED")
    order(s, st, acc, "PENDING")
    assert not is_locked(s, st.id)
    order(s, st, acc, "FILLED")
    assert is_locked(s, st.id)
    st2 = make(s, "B")
    s.add(Position(account_id=acc, strategy_id=st2.id, symbol_id=1, shares=Decimal(1),
                   avg_cost=Decimal(1), opened_on=D, status="CLOSED"))
    s.flush()
    assert is_locked(s, st2.id)


def test_locked_edits(s, acc):
    st = make(s)
    order(s, st, acc, "FILLED")
    new = deepcopy(SEED_RSI_DEF)
    new["stop_pct"] = 5
    with pytest.raises(StrategyLocked):
        update_strategy(s, st.id, definition=new)
    update_strategy(s, st.id, definition=deepcopy(SEED_RSI_DEF))  # unchanged: not an edit
    update_strategy(s, st.id, name="Renamed", active=False)
    assert st.name == "Renamed" and not st.active
    other = make(s, "B")
    with pytest.raises(ValueError):
        update_strategy(s, other.id, name="Renamed")
    update_strategy(s, other.id, definition=new)
    assert other.definition["stop_pct"] == 5


def test_duplicate_and_archive(s):
    st = make(s, "A")
    assert duplicate_strategy(s, st.id).name == "A (copy)"
    assert duplicate_strategy(s, st.id).name == "A (copy 2)"
    archive_strategy(s, st.id)
    assert st.archived and not st.active
    restore_strategy(s, st.id)
    assert not st.archived and st.active


def test_delete(s, acc):
    st = make(s)
    s.add(AccountStrategy(account_id=acc, strategy_id=st.id))
    sig = Signal(run_date=D, strategy_id=st.id, symbol_id=1, side="BUY", close=Decimal(1),
                 rank_score=1.0)
    s.add(sig)
    s.flush()
    s.add(SignalAction(signal_id=sig.id, account_id=acc, status="SKIPPED"))
    o = order(s, st, acc, "CANCELLED")
    o.signal_id = sig.id
    s.flush()
    delete_strategy(s, st.id)
    assert s.get(Strategy, st.id) is None
    assert not list(s.scalars(select(Signal))) and not list(s.scalars(select(SignalAction)))
    assert not list(s.scalars(select(AccountStrategy).where(AccountStrategy.strategy_id == st.id)))
    s.refresh(o)
    assert o.signal_id is None and o.strategy_id is None


def test_delete_locked(s, acc):
    st = make(s)
    order(s, st, acc, "FILLED")
    with pytest.raises(StrategyInUse):
        delete_strategy(s, st.id)


def test_unique_account_name(s):
    assert unique_account_name(s, "Paper") == "Paper"
    s.add(Account(name="Paper"))
    s.flush()
    assert unique_account_name(s, "Paper") == "Paper 2"


def test_duplicate_long_name(s):
    st = make(s, "x" * 60)
    a, b = duplicate_strategy(s, st.id), duplicate_strategy(s, st.id)
    assert len(a.name) <= 60 and len(b.name) <= 60 and len({st.name, a.name, b.name}) == 3
    assert a.definition == st.definition and a.definition is not st.definition


def test_locked_raw_seed_definition_resubmit(s, acc):
    st = make(s)
    st.definition = deepcopy(SEED_RSI_DEF)  # raw, as seed.py stores it
    s.add(Position(account_id=acc, strategy_id=st.id, symbol_id=1, shares=Decimal(1),
                   avg_cost=Decimal(1), opened_on=D))
    s.flush()
    assert is_locked(s, st.id)
    update_strategy(s, st.id, definition=deepcopy(SEED_RSI_DEF))


def test_cannot_resume_an_archived_strategy(s):
    st = make(s)
    archive_strategy(s, st.id)
    with pytest.raises(ValueError, match="restore it first"):
        update_strategy(s, st.id, active=True)
    assert update_strategy(s, st.id, active=False).archived is True


def test_direction_locks_with_rules(s, acc):
    st = make(s)
    order(s, st, acc, "FILLED")
    with pytest.raises(StrategyLocked):
        update_strategy(s, st.id, definition={**deepcopy(SEED_RSI_DEF), "direction": "SHORT"})
    other = make(s, "B")
    update_strategy(s, other.id, definition={**deepcopy(SEED_RSI_DEF), "direction": "SHORT"})
    assert other.definition["direction"] == "SHORT"
