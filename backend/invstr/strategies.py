"""Strategy service: create, edit, lock, duplicate, archive, delete. Flushes, never commits."""
from copy import deepcopy

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr.accounts import delete_account
from invstr.day.rules import DayStrategyDef
from invstr.models import (
    Account,
    AccountStrategy,
    DayEvent,
    DayOrder,
    DayReplay,
    Order,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Watchlist,
    WatchlistItem,
)
from invstr.strategy.rules import StrategyDef

MAX_NAME = 60
MAX_REASON = 200


class StrategyLocked(ValueError):
    """Rules of a strategy that has traded cannot be edited."""


class StrategyInUse(ValueError):
    """A strategy that has traded cannot be deleted."""


def get_strategy(s: Session, strategy_id: int) -> Strategy:
    st = s.get(Strategy, strategy_id)
    if st is None:
        raise LookupError(f"strategy {strategy_id} not found")
    return st


def is_locked(s: Session, strategy_id: int) -> bool:
    """Traded: it owns any position (any status), any FILLED order or any FILLED day order.
    Replays don't count (their hidden REPLAY accounts are ignored), so a strategy can be
    replayed, tweaked and replayed again."""
    real = select(Account.id).where(Account.kind != "REPLAY")
    for model in (Position, Order, DayOrder):
        q = select(model.id).where(model.strategy_id == strategy_id,
                                   model.account_id.in_(real))
        if model is not Position:
            q = q.where(model.status == "FILLED")
        if s.scalar(q.limit(1)) is not None:
            return True
    return False


def _clean_name(s: Session, name, exclude_id: int | None = None) -> str:
    name = str(name).strip()
    if not 1 <= len(name) <= MAX_NAME:
        raise ValueError(f"name must be 1-{MAX_NAME} characters")
    other = s.scalar(select(Strategy).where(Strategy.name == name))
    if other is not None and other.id != exclude_id:
        raise ValueError(f"a strategy named {name!r} already exists")
    return name


def clean_definition(definition, kind: str = "INVESTING") -> dict:
    if kind not in ("INVESTING", "DAY"):
        raise ValueError("kind must be INVESTING or DAY")
    model = DayStrategyDef if kind == "DAY" else StrategyDef
    try:
        return model.model_validate(definition).model_dump(mode="json")
    except ValidationError as e:
        raise ValueError(f"invalid strategy definition: {e}") from e


def _normalized(definition: dict, kind: str = "INVESTING") -> dict:
    """Stored definition in normalized form; the raw dict if it no longer validates."""
    model = DayStrategyDef if kind == "DAY" else StrategyDef
    try:
        return model.model_validate(definition).model_dump(mode="json")
    except ValidationError:
        return definition


def _clean_watchlists(s: Session, ids) -> list[int]:
    ids = list(dict.fromkeys(int(i) for i in ids))
    if ids:
        known = set(s.scalars(select(Watchlist.id).where(Watchlist.id.in_(ids))))
        missing = [i for i in ids if i not in known]
        if missing:
            raise ValueError(f"unknown watchlist ids: {missing}")
    return ids


def scanned_symbol_ids(s: Session, st: Strategy) -> set[int]:
    """Symbols of the strategy's watchlists, or of all watchlists when it has none picked."""
    q = select(WatchlistItem.symbol_id)
    if st.watchlist_ids:
        q = q.where(WatchlistItem.watchlist_id.in_(st.watchlist_ids))
    return set(s.scalars(q))


def _clean_reason(reason: str | None) -> str | None:
    if reason is not None and len(reason) > MAX_REASON:
        raise ValueError(f"reason can be at most {MAX_REASON} characters")
    return reason


def create_strategy(s: Session, *, name: str, definition: dict,
                    watchlist_ids: list[int], created_by: str | None = None,
                    reason: str | None = None, kind: str = "INVESTING") -> Strategy:
    st = Strategy(name=_clean_name(s, name), definition=clean_definition(definition, kind),
                  kind=kind,
                  watchlist_ids=_clean_watchlists(s, watchlist_ids), active=True, archived=False,
                  created_by=created_by, reason=_clean_reason(reason))
    s.add(st)
    s.flush()
    return st


def update_strategy(s: Session, strategy_id: int, *, name: str | None = None,
                    definition: dict | None = None, watchlist_ids: list[int] | None = None,
                    active: bool | None = None) -> Strategy:
    st = get_strategy(s, strategy_id)
    if active and st.archived:
        raise ValueError("this strategy is archived; restore it first")
    new_name = _clean_name(s, name, exclude_id=st.id) if name is not None else None
    new_def = None
    if definition is not None:
        new_def = clean_definition(definition, st.kind)
        if new_def != _normalized(st.definition, st.kind):
            if is_locked(s, st.id):
                raise StrategyLocked("this strategy has traded; duplicate it to change its rules")
        else:
            new_def = None
    new_lists = _clean_watchlists(s, watchlist_ids) if watchlist_ids is not None else None
    if new_name is not None:
        st.name = new_name
    if new_def is not None:
        st.definition = new_def
    if active is not None:
        st.active = active
    if new_lists is not None:
        st.watchlist_ids = new_lists
        s.flush()
        scanned = scanned_symbol_ids(s, st)
        stale = select(Signal).where(Signal.strategy_id == st.id, Signal.side == "BUY",
                                     Signal.status == "NEW", Signal.replay_id.is_(None))
        for sig in s.scalars(stale):
            if sig.symbol_id not in scanned:
                sig.status = "SUPERSEDED"
    s.flush()
    return st


def duplicate_strategy(s: Session, strategy_id: int, *, created_by: str | None = None,
                       reason: str | None = None) -> Strategy:
    src = get_strategy(s, strategy_id)
    n = 1
    while True:
        suffix = " (copy)" if n == 1 else f" (copy {n})"
        name = src.name[:MAX_NAME - len(suffix)].rstrip() + suffix
        if s.scalar(select(Strategy.id).where(Strategy.name == name)) is None:
            break
        n += 1
    st = Strategy(name=name, definition=deepcopy(src.definition),
                  watchlist_ids=list(src.watchlist_ids), active=True, archived=False,
                  created_by=created_by, reason=_clean_reason(reason), kind=src.kind)
    s.add(st)
    s.flush()
    return st


def archive_strategy(s: Session, strategy_id: int) -> Strategy:
    st = get_strategy(s, strategy_id)
    st.archived, st.active = True, False
    s.flush()
    return st


def restore_strategy(s: Session, strategy_id: int) -> Strategy:
    st = get_strategy(s, strategy_id)
    st.archived, st.active = False, True
    s.flush()
    return st


def delete_strategy(s: Session, strategy_id: int) -> None:
    """Delete a strategy that hasn't traded, with its signals, its replays (and their REPLAY
    accounts); orders and day events keep their rows without it. Flushes."""
    st = get_strategy(s, strategy_id)
    if is_locked(s, st.id):
        raise StrategyInUse("this strategy has traded; archive it instead")
    replays = list(s.scalars(select(DayReplay).where(DayReplay.strategy_id == st.id)))
    if any(r.status in ("QUEUED", "RUNNING") for r in replays):
        raise StrategyInUse("a replay of this strategy is running; delete it when it's done")
    sig_ids = list(s.scalars(select(Signal.id).where(Signal.strategy_id == st.id)))
    if sig_ids:  # before the replays go: replay signals reference them
        s.execute(delete(SignalAction).where(SignalAction.signal_id.in_(sig_ids)))
        s.execute(update(Order).where(Order.signal_id.in_(sig_ids)).values(signal_id=None))
        s.execute(delete(Signal).where(Signal.id.in_(sig_ids)))
    for account_id in {r.account_id for r in replays}:
        delete_account(s, account_id)
    for model in (Order, DayOrder, DayEvent):
        s.execute(update(model).where(model.strategy_id == st.id).values(strategy_id=None))
    s.execute(delete(AccountStrategy).where(AccountStrategy.strategy_id == st.id))
    s.delete(st)
    s.flush()
