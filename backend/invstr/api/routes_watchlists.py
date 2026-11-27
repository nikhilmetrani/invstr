from __future__ import annotations

import csv
import io
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from invstr.api.deps import SessionDep, now_of
from invstr.api.schemas import TICKER_MAX, SymbolBody, WatchlistBody, jsonable
from invstr.data.types import SourceUnavailable
from invstr.data.yahoo import slug_for
from invstr.models import Account, Symbol, Watchlist, WatchlistItem
from invstr.services.watchlists import (
    add_to_watchlist,
    find_or_create_symbol,
    get_watchlist,
    remove_from_watchlist,
    start_backfill,
    watchlist_stocks,
)

router = APIRouter(prefix="/api")
CURRENCIES = {"CAD", "USD"}


def _symbol_view(sym: Symbol) -> dict:
    return {"id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "exchange": sym.exchange, "con_id": sym.con_id, "name": sym.name,
            "slug": slug_for(sym.ticker, sym.currency, sym.exchange or "")}


def _watchlist_view(s: Session, wl: Watchlist) -> dict:
    syms = s.scalars(
        select(Symbol).join(WatchlistItem, WatchlistItem.symbol_id == Symbol.id)
        .where(WatchlistItem.watchlist_id == wl.id).order_by(Symbol.ticker))
    return {"id": wl.id, "name": wl.name, "items": [_symbol_view(x) for x in syms]}


def _get(s: Session, watchlist_id: int) -> Watchlist:
    try:
        return get_watchlist(s, watchlist_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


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


@router.get("/watchlists/{watchlist_id}/stocks")
def get_watchlist_stocks(watchlist_id: int, request: Request, s: SessionDep):
    try:
        return jsonable(watchlist_stocks(s, watchlist_id, now_of(request)))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.delete("/watchlists/{watchlist_id}", status_code=204)
def delete_watchlist(watchlist_id: int, s: SessionDep):
    wl = _get(s, watchlist_id)
    for acc in s.scalars(select(Account)):  # accounts that ticked it no longer buy from it
        if wl.id in (acc.watchlist_ids or []):
            acc.watchlist_ids = [i for i in acc.watchlist_ids if i != wl.id]
    s.execute(delete(WatchlistItem).where(WatchlistItem.watchlist_id == wl.id))
    s.delete(wl)
    s.commit()
    return Response(status_code=204)


@router.post("/watchlists/{watchlist_id}/items", status_code=201)
def add_item(watchlist_id: int, body: SymbolBody, request: Request, s: SessionDep):
    wl = _get(s, watchlist_id)
    sym = find_or_create_symbol(s, body.ticker, body.currency, body.exchange, body.con_id)
    if add_to_watchlist(s, wl, sym):
        s.commit()
        start_backfill(request.app.state, [sym.id])
    return jsonable(_watchlist_view(s, wl))


@router.delete("/watchlists/{watchlist_id}/items/{symbol_id}")
def remove_item(watchlist_id: int, symbol_id: int, s: SessionDep):
    wl = _get(s, watchlist_id)
    try:
        remove_from_watchlist(s, wl, symbol_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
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
            sym = find_or_create_symbol(s, ticker, ccy, r.get("exchange", ""))
            if add_to_watchlist(s, wl, sym):
                added += 1
                new_ids.append(sym.id)
            else:
                skipped.append({"row": n, "reason": "already on this watchlist"})
    s.commit()
    if new_ids:
        start_backfill(request.app.state, new_ids)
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


@router.post("/symbols")
def upsert_symbol(body: SymbolBody, request: Request, response: Response, s: SessionDep):
    """Resolve a search result to a Symbol row without touching any watchlist.

    A new symbol's price history is fetched in the background."""
    existed = s.scalar(select(Symbol.id).where(
        Symbol.ticker == body.ticker, Symbol.currency == body.currency)) is not None
    sym = find_or_create_symbol(s, body.ticker, body.currency, body.exchange, body.con_id)
    s.commit()
    if not existed:
        start_backfill(request.app.state, [sym.id])
    response.status_code = 200 if existed else 201
    return jsonable(_symbol_view(sym))
