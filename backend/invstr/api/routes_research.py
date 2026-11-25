"""Research notes: the latest per stock, a stock's history, delete, and the request text."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from invstr.api.deps import SessionDep
from invstr.services import research

router = APIRouter(prefix="/api")


@router.get("/research/latest")
def latest(s: SessionDep, symbol_ids: str = "") -> dict:
    try:
        ids = [int(x) for x in symbol_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(422, "symbol_ids must be comma-separated numbers") from None
    return {str(k): v for k, v in research.latest_for(s, ids).items()}


@router.get("/research/request")
def request_text(s: SessionDep, symbol_id: int, account_id: int | None = None) -> dict:
    try:
        return {"text": research.request_text(s, symbol_id, account_id)}
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/symbols/{symbol_id}/research")
def history(s: SessionDep, symbol_id: int) -> list[dict]:
    try:
        return research.notes_for(s, symbol_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.delete("/research/{note_id}", status_code=204)
def delete(s: SessionDep, note_id: int) -> Response:
    try:
        research.delete_note(s, note_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    return Response(status_code=204)
