"""The All accounts page: `GET /api/overview` and its combined history."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request

from invstr.api.deps import SessionDep, now_of, today_of
from invstr.services.overview import combined_history, overview

router = APIRouter(prefix="/api/overview")


@router.get("")
def get_overview(request: Request, s: SessionDep):
    return overview(s, today_of(request), now=now_of(request))


@router.get("/history")
def get_history(request: Request, s: SessionDep,
                range_: Literal["1W", "1M", "3M", "1Y", "ALL"] = Query("ALL", alias="range"),
                kind: Literal["INVESTING", "DAY"] | None = None):
    return combined_history(s, today_of(request), range_, kind)
