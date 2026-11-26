"""Stock page endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from invstr.api.deps import SessionDep, now_of
from invstr.models import Symbol
from invstr.services import outside

router = APIRouter(prefix="/api")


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
