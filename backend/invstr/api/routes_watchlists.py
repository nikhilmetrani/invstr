from __future__ import annotations

import csv
import io
import logging
import threading
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from invstr.api.deps import SessionDep
from invstr.api.schemas import TICKER_MAX, SymbolBody, WatchlistBody, jsonable
from invstr.calendar import latest_completed_session
from invstr.data.types import SourceUnavailable
from invstr.engine.daily_run import RUN_LOCK, backfill_bars, refresh_latest_signals
from invstr.models import Strategy, Symbol, Watchlist, WatchlistItem

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
CURRENCIES = {"CAD", "USD"}


def _symbol_view(sym: Symbol) -> dict:
    return {"id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "exchange": sym.exchange, "con_id": sym.con_id, "name": sym.name}


def _watchlist_view(s: Session, wl: Watchlist) -> dict:
    syms = s.scalars(
        select(Symbol).join(WatchlistItem, WatchlistItem.symbol_id == Symbol.id)
        .where(WatchlistItem.watchlist_id == wl.id).order_by(Symbol.ticker))
    return {"id": wl.id, "name": wl.name, "items": [_symbol_view(x) for x in syms]}


def _get(s: Session, watchlist_id: int) -> Watchlist:
    wl = s.get(Watchlist, watchlist_id)
    if wl is None:
        raise HTTPException(404, "watchlist not found")
    return wl


def _find_or_create_symbol(s: Session, ticker: str, currency: str, exchange: str = "",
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


def _add_item(s: Session, wl: Watchlist, sym: Symbol) -> bool:
    if s.get(WatchlistItem, (wl.id, sym.id)) is not None:
        return False
    s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    s.flush()
    return True


@router.get("/watchlists")
def list_watchlists(s: SessionDep):
    return jsonable([_watchlist_view(s, wl)
                     for wl in s.scalars(select(Watchlist).order_by(Watchlist.id))])


@router.post("/watchlists", status_code=201)
def create_watchlist(body: WatchlistBody, s: SessionDep):
    wl = Watchlist(name=body.name)
    s.add(wl)
    try:
        s.commit()
    except IntegrityError as e:
        s.rollback()
        raise HTTPException(409, "a watchlist with that name already exists") from e
    return jsonable(_watchlist_view(s, wl))


@router.delete("/watchlists/{watchlist_id}", status_code=204)
def delete_watchlist(watchlist_id: int, s: SessionDep):
    wl = _get(s, watchlist_id)
    users = [st for st in s.scalars(select(Strategy).order_by(Strategy.id))
             if wl.id in (st.watchlist_ids or [])]
    for st in users:
        if len(st.watchlist_ids) == 1:  # an empty list would mean "all watchlists"
            raise HTTPException(
                409, f"used by strategy {st.name}; change its stock lists first")
    for st in users:
        st.watchlist_ids = [i for i in st.watchlist_ids if i != wl.id]
    s.execute(delete(WatchlistItem).where(WatchlistItem.watchlist_id == wl.id))
    s.delete(wl)
    s.commit()
    return Response(status_code=204)


@router.post("/watchlists/{watchlist_id}/items", status_code=201)
def add_item(watchlist_id: int, body: SymbolBody, request: Request, s: SessionDep):
    wl = _get(s, watchlist_id)
    sym = _find_or_create_symbol(s, body.ticker, body.currency, body.exchange, body.con_id)
    if _add_item(s, wl, sym):
        s.commit()
        start_backfill(request, [sym.id])
    return jsonable(_watchlist_view(s, wl))


@router.delete("/watchlists/{watchlist_id}/items/{symbol_id}")
def remove_item(watchlist_id: int, symbol_id: int, s: SessionDep):
    wl = _get(s, watchlist_id)
    item = s.get(WatchlistItem, (wl.id, symbol_id))
    if item is None:
        raise HTTPException(404, "symbol is not on this watchlist")
    s.delete(item)
    s.commit()
    return jsonable(_watchlist_view(s, wl))


@router.post("/watchlists/{watchlist_id}/import")
def import_csv(watchlist_id: int, body: Annotated[bytes, Body(media_type="text/csv")],
               request: Request, s: SessionDep):
    """CSV body with header `ticker,currency[,exchange]`. `row` is the file line number
    (the header is row 1), so it matches what a spreadsheet shows."""
    wl = _get(s, watchlist_id)
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise HTTPException(422, "CSV must be UTF-8 text") from e
    reader = csv.DictReader(io.StringIO(text))
    fields = {(f or "").strip().lower() for f in reader.fieldnames or []}
    if not {"ticker", "currency"} <= fields:
        raise HTTPException(422, "CSV header must include ticker,currency")
    added, skipped, new_ids = 0, [], []
    for row in reader:
        n = reader.line_num
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()
             if isinstance(v, str) or v is None}
        ticker, ccy = r.get("ticker", "").upper(), r.get("currency", "").upper()
        if not ticker:
            skipped.append({"row": n, "reason": "missing ticker"})
        elif len(ticker) > TICKER_MAX:
            skipped.append({"row": n, "reason": f"ticker longer than {TICKER_MAX} characters"})
        elif ccy not in CURRENCIES:
            skipped.append({"row": n, "reason": f"unsupported currency {ccy or '(blank)'!r}"})
        else:
            sym = _find_or_create_symbol(s, ticker, ccy, r.get("exchange", ""))
            if _add_item(s, wl, sym):
                added += 1
                new_ids.append(sym.id)
            else:
                skipped.append({"row": n, "reason": "already on this watchlist"})
    s.commit()
    if new_ids:
        start_backfill(request, new_ids)
    return {"added": added, "skipped": skipped}


@router.get("/symbols/search")
def search_symbols(request: Request, q: str = Query(min_length=1)):
    try:
        refs = request.app.state.symbol_search(q)
    except SourceUnavailable as e:
        detail = ("IBKR gateway not connected" if request.app.state.ibkr_enabled
                  else "Yahoo symbol search unavailable")
        raise HTTPException(503, detail) from e
    return [{"ticker": r.ticker, "currency": r.currency, "exchange": r.exchange,
             "con_id": r.con_id} for r in refs]


def start_backfill(request: Request, symbol_ids: list[int]) -> None:
    """In a background thread, fetch history for these symbols if they have none, then
    evaluate signals on the latest run day's close, so a stock just added to a watchlist
    shows its signal now and the ticket has a price.

    Skipped if a run holds RUN_LOCK (the fetch uses the runs' sources and client id); the
    run's own catch-up backfills symbols without bars and refreshes signals when it ends."""
    state = request.app.state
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


@router.post("/symbols")
def upsert_symbol(body: SymbolBody, request: Request, response: Response, s: SessionDep):
    """Resolve a search result to a Symbol row without touching any watchlist.

    A new symbol's price history is fetched in the background."""
    existed = s.scalar(select(Symbol.id).where(
        Symbol.ticker == body.ticker, Symbol.currency == body.currency)) is not None
    sym = _find_or_create_symbol(s, body.ticker, body.currency, body.exchange, body.con_id)
    s.commit()
    if not existed:
        start_backfill(request, [sym.id])
    response.status_code = 200 if existed else 201
    return jsonable(_symbol_view(sym))
