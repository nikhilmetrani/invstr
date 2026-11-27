"""Stock page endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select

from invstr.api.deps import SessionDep, now_of, today_of
from invstr.api.schemas import jsonable
from invstr.data.yahoo import slug_candidates, slug_for
from invstr.models import Symbol
from invstr.services import outside, stock_page

router = APIRouter(prefix="/api")


@router.get("/stocks/resolve/{slug}")
def resolve_stock(s: SessionDep, slug: str) -> dict:
    for ticker, currency, exchange in slug_candidates(slug):
        q = select(Symbol).where(Symbol.ticker == ticker, Symbol.currency == currency)
        if exchange is not None:
            q = q.where(func.upper(Symbol.exchange) == exchange)
        sym = s.scalars(q.order_by(Symbol.id)).first()
        if sym is not None:
            return {"id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
                    "exchange": sym.exchange or "",
                    "slug": slug_for(sym.ticker, sym.currency, sym.exchange or "")}
    raise HTTPException(404, "unknown stock")


@router.get("/stocks/{symbol_id}/outside")
def outside_part(request: Request, response: Response, s: SessionDep, symbol_id: int,
                 part: str) -> dict:
    if part not in outside.PARTS:
        raise HTTPException(422, f"part must be one of {', '.join(outside.PARTS)}")
    if s.get(Symbol, symbol_id) is None:
        raise HTTPException(404, "unknown stock")
    code, body = outside.get_part(request.app.state.session_factory, s, symbol_id, part,
                                  now_of(request))
    response.status_code = code
    return body


@router.get("/stocks/{symbol_id}/bars")
def stock_bars(request: Request, s: SessionDep, symbol_id: int, range: str = "1Y") -> dict:
    if range != "1D" and range not in stock_page.RANGES:
        raise HTTPException(422, f"range must be one of 1D, {', '.join(stock_page.RANGES)}")
    if s.get(Symbol, symbol_id) is None:
        raise HTTPException(404, "unknown stock")
    return stock_page.bars_for(s, symbol_id, range, now_of(request))


@router.get("/stocks/{symbol_id}")
def stock_summary(request: Request, s: SessionDep, symbol_id: int, account_id: int,
                  all_strategies: int = 0) -> dict:
    try:
        out = stock_page.stock_summary(s, symbol_id, account_id, now_of(request),
                                       today_of(request), all_strategies=bool(all_strategies))
    except LookupError:
        raise HTTPException(404, "unknown stock or account") from None
    return jsonable(out)


@router.get("/stocks/{symbol_id}/history")
def stock_history(s: SessionDep, symbol_id: int) -> dict:
    if s.get(Symbol, symbol_id) is None:
        raise HTTPException(404, "unknown stock")
    return jsonable(stock_page.history(s, symbol_id))
