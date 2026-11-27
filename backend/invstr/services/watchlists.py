"""Watchlist stocks: finding or creating the symbol, adding and removing it, and fetching a
new stock's prices in the background. Shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from invstr.calendar import latest_completed_session
from invstr.engine.daily_run import RUN_LOCK, backfill_bars, refresh_latest_signals
from invstr.models import Account, Position, Run, Signal, Symbol, Watchlist, WatchlistItem
from invstr.services.quotes import quotes_for

log = logging.getLogger(__name__)


def get_watchlist(s: Session, watchlist_id: int) -> Watchlist:
    wl = s.get(Watchlist, watchlist_id)
    if wl is None:
        raise LookupError("watchlist not found")
    return wl


def create_watchlist(s: Session, name: str) -> Watchlist:
    """A new empty watchlist; ValueError if one has that name already. Flushes."""
    name = name.strip()
    if not name:
        raise ValueError("a watchlist needs a name")
    if len(name) > 100:
        raise ValueError("a watchlist name is at most 100 characters")
    if s.scalar(select(Watchlist.id).where(Watchlist.name == name)) is not None:
        raise ValueError(f'a watchlist named "{name}" already exists')
    wl = Watchlist(name=name)
    s.add(wl)
    s.flush()
    return wl


def accounts_ticking(s: Session, wl: Watchlist) -> list[Account]:
    """The live accounts that chose `wl` by name (not through "all watchlists")."""
    return [a for a in s.scalars(select(Account).where(Account.kind != "REPLAY")
                                 .order_by(Account.id))
            if not a.watchlists_all and wl.id in (a.watchlist_ids or [])]


def delete_watchlist(s: Session, wl: Watchlist) -> None:
    """Delete `wl` and its items; accounts that ticked it no longer buy from it. The stocks
    themselves, their prices and positions stay. Flushes."""
    for acc in s.scalars(select(Account)):
        if wl.id in (acc.watchlist_ids or []):
            acc.watchlist_ids = [i for i in acc.watchlist_ids if i != wl.id]
    s.execute(delete(WatchlistItem).where(WatchlistItem.watchlist_id == wl.id))
    s.delete(wl)
    s.flush()


def list_watchlists(s: Session) -> list[dict]:
    """Every watchlist with its stocks (by ticker) and the live accounts that buy from it."""
    accounts = list(s.scalars(select(Account).where(Account.kind != "REPLAY")
                              .order_by(Account.id)))
    out = []
    for wl in s.scalars(select(Watchlist).order_by(Watchlist.id)):
        syms = s.scalars(
            select(Symbol).join(WatchlistItem, WatchlistItem.symbol_id == Symbol.id)
            .where(WatchlistItem.watchlist_id == wl.id).order_by(Symbol.ticker))
        out.append({
            "id": wl.id, "name": wl.name,
            "used_by": [{"id": a.id, "name": a.name,
                         "how": "all watchlists" if a.watchlists_all else "chosen"}
                        for a in accounts
                        if a.watchlists_all or wl.id in (a.watchlist_ids or [])],
            "stocks": [{"symbol_id": x.id, "ticker": x.ticker, "exchange": x.exchange,
                        "currency": x.currency, "name": x.name} for x in syms]})
    return out


def watchlist_stocks(s: Session, watchlist_id: int, now: datetime) -> dict:
    """A watchlist's stocks (by ticker) with price, today's change, today's buy signals and
    the accounts holding each, plus the accounts that use the list. Raises LookupError for an
    unknown id. REPLAY accounts and replay signals are left out."""
    wl = get_watchlist(s, watchlist_id)
    syms = list(s.scalars(
        select(Symbol).join(WatchlistItem, WatchlistItem.symbol_id == Symbol.id)
        .where(WatchlistItem.watchlist_id == wl.id).order_by(Symbol.ticker)))
    ids = [x.id for x in syms]
    accounts = list(s.scalars(select(Account).where(Account.kind != "REPLAY")
                              .order_by(Account.id)))
    used_by = [a.name for a in accounts if a.watchlists_all or wl.id in (a.watchlist_ids or [])]
    run_date = s.scalar(select(Run.market_date).where(Run.status == "OK")
                        .order_by(Run.market_date.desc(), Run.id.desc()).limit(1))
    buys: dict[int, int] = {}
    if run_date is not None and ids:
        buys = dict(s.execute(
            select(Signal.symbol_id, func.count()).where(
                Signal.side == "BUY", Signal.status == "NEW", Signal.replay_id.is_(None),
                Signal.run_date == run_date, Signal.symbol_id.in_(ids))
            .group_by(Signal.symbol_id)).all())
    names = {a.id: a.name for a in accounts}
    held: dict[int, list[str]] = {}
    for sid, aid in s.execute(
            select(Position.symbol_id, Position.account_id).where(
                Position.status == "OPEN", Position.symbol_id.in_(ids),
                Position.account_id.in_(list(names))).distinct().order_by(Position.account_id)):
        held.setdefault(sid, []).append(names[aid])
    quotes = quotes_for(s, ids, now) if ids else {}
    return {"id": wl.id, "name": wl.name, "used_by": used_by, "stocks": [
        {"symbol_id": x.id, "ticker": x.ticker, "exchange": x.exchange, "currency": x.currency,
         "price": quotes[x.id]["price"], "change_pct": quotes[x.id]["change_pct"],
         "buy_signals": buys.get(x.id, 0), "held_in": held.get(x.id, [])} for x in syms]}


def find_or_create_symbol(s: Session, ticker: str, currency: str, exchange: str = "",
                          con_id: int | None = None) -> Symbol:
    sym = s.scalar(select(Symbol).where(Symbol.ticker == ticker, Symbol.currency == currency))
    if sym is None:
        sym = Symbol(ticker=ticker, currency=currency, exchange=exchange, con_id=con_id,
                     name=ticker)
        s.add(sym)
        s.flush()
    else:
        if not sym.exchange and exchange:
            sym.exchange = exchange
        if sym.con_id is None and con_id is not None:
            sym.con_id = con_id
    return sym


def add_to_watchlist(s: Session, wl: Watchlist, sym: Symbol) -> bool:
    """Put `sym` on `wl`; False if it is already there. Flushes."""
    if s.get(WatchlistItem, (wl.id, sym.id)) is not None:
        return False
    s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    s.flush()
    return True


def remove_from_watchlist(s: Session, wl: Watchlist, symbol_id: int) -> None:
    """Take a stock off `wl`; LookupError if it is not there. Flushes."""
    item = s.get(WatchlistItem, (wl.id, symbol_id))
    if item is None:
        raise LookupError("symbol is not on this watchlist")
    s.delete(item)
    s.flush()


def start_backfill(state, symbol_ids: list[int]) -> None:
    """In a background thread, fetch history for these symbols if they have none, then
    evaluate signals on the latest run day's close, so a stock just added to a watchlist
    shows its signal now and the ticket has a price. `state` is the FastAPI app state.

    Skipped if a run holds RUN_LOCK (the fetch uses the runs' sources and client id); the
    run's own catch-up backfills symbols without bars and refreshes signals when it ends."""
    now = state.clock()

    def work() -> None:
        if not RUN_LOCK.acquire():
            log.info("bar backfill skipped: a run is in progress")
            return
        try:
            through = latest_completed_session(now)
            if through is None:
                return
            with state.session_factory() as s:
                syms = [sym for i in symbol_ids if (sym := s.get(Symbol, i)) is not None]
                backfill_bars(s, syms, through, state.sources)
                s.commit()
                refresh_latest_signals(s)
                s.commit()
        except Exception:
            log.exception("bar backfill crashed")
        finally:
            RUN_LOCK.release()

    thread = threading.Thread(target=work, name="bar-backfill", daemon=True)
    state.backfill_thread = thread
    thread.start()
