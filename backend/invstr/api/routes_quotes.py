"""A stock's live price and today's change."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from invstr.api.deps import SessionDep, now_of
from invstr.services import quotes

router = APIRouter(prefix="/api")


@router.get("/symbols/{symbol_id}/quote")
def get_quote(symbol_id: int, request: Request, s: SessionDep, extended: bool = False) -> dict:
    try:
        return quotes.quote(s, symbol_id, now_of(request), fetch=True, extended=extended)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
