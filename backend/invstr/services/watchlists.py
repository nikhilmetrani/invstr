"""Watchlist stocks: finding or creating the symbol, adding and removing it, and fetching a
new stock's prices in the background. Shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

import logging
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.calendar import latest_completed_session
from invstr.engine.daily_run import RUN_LOCK, backfill_bars, refresh_latest_signals
from invstr.models import Symbol, Watchlist, WatchlistItem

log = logging.getLogger(__name__)


def get_watchlist(s: Session, watchlist_id: int) -> Watchlist:
    wl = s.get(Watchlist, watchlist_id)
    if wl is None:
        raise LookupError("watchlist not found")
    return wl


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
