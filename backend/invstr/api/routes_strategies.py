"""Strategies (CRUD, test accounts) and the cross-account comparison."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from invstr.api.deps import SessionDep, today_of
from invstr.api.schemas import (
    StrategyCreateBody,
    StrategyTestBody,
    StrategyUpdateBody,
    jsonable,
)
from invstr.services.claude_actions import list_actions
from invstr.services.scorecard import scorecard
from invstr.services.strategies import (
    StrategyNotRunnable,
    compare_rows,
    start_day_test,
    start_strategy_test,
    strategy_row,
    strategy_rows,
)
from invstr.strategies import (
    StrategyInUse,
    StrategyLocked,
    archive_strategy,
    create_strategy,
    delete_strategy,
    duplicate_strategy,
    get_strategy,
    restore_strategy,
    update_strategy,
)

router = APIRouter(prefix="/api")


def _not_found(e: LookupError) -> HTTPException:
    return HTTPException(404, str(e))


@router.get("/strategies")
def list_strategies(request: Request, s: SessionDep, archived: bool = False,
                    kind: Literal["DAY", "INVESTING", "all"] = "INVESTING"):
    return strategy_rows(s, archived=archived, today=today_of(request),
                         kind=None if kind == "all" else kind)


def _one(request, s, strategy_id: int) -> dict:
    return jsonable(strategy_row(s, get_strategy(s, strategy_id), today_of(request)))


@router.post("/strategies", status_code=201)
def new_strategy(body: StrategyCreateBody, request: Request, s: SessionDep):
    try:
        st = create_strategy(s, name=body.name, definition=body.definition,
                             watchlist_ids=body.watchlist_ids, kind=body.kind)
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return _one(request, s, st.id)


@router.put("/strategies/{strategy_id}")
def edit_strategy(strategy_id: int, body: StrategyUpdateBody, request: Request, s: SessionDep):
    try:
        update_strategy(s, strategy_id, **body.model_dump(exclude_unset=True))
    except LookupError as e:
        s.rollback()
        raise _not_found(e) from e
    except StrategyLocked as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return _one(request, s, strategy_id)


def _action(fn, request, s, strategy_id: int):
    try:
        st = fn(s, strategy_id)
    except LookupError as e:
        s.rollback()
        raise _not_found(e) from e
    s.commit()
    return _one(request, s, st.id)


@router.post("/strategies/{strategy_id}/duplicate", status_code=201)
def copy_strategy(strategy_id: int, request: Request, s: SessionDep):
    return _action(duplicate_strategy, request, s, strategy_id)


@router.post("/strategies/{strategy_id}/archive")
def archive(strategy_id: int, request: Request, s: SessionDep):
    return _action(archive_strategy, request, s, strategy_id)


@router.post("/strategies/{strategy_id}/restore")
def restore(strategy_id: int, request: Request, s: SessionDep):
    return _action(restore_strategy, request, s, strategy_id)


@router.delete("/strategies/{strategy_id}", status_code=204)
def remove_strategy(strategy_id: int, s: SessionDep):
    try:
        delete_strategy(s, strategy_id)
    except LookupError as e:
        s.rollback()
        raise _not_found(e) from e
    except StrategyInUse as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()


@router.post("/strategies/{strategy_id}/test", status_code=201)
def test_strategy(strategy_id: int, request: Request, s: SessionDep,
                  body: StrategyTestBody | None = None):
    body = body or StrategyTestBody()
    activated = None
    try:
        if get_strategy(s, strategy_id).kind == "DAY":
            if body.starting_cash_cad is not None:
                raise ValueError("day tests start with C$25,000 + US$25,000")
            acc, activated = start_day_test(s, strategy_id, name=body.name,
                                            today=today_of(request))
        else:
            acc = start_strategy_test(s, strategy_id, name=body.name,
                                      starting_cash_cad=body.starting_cash_cad,
                                      today=today_of(request))
    except LookupError as e:
        s.rollback()
        raise _not_found(e) from e
    except StrategyNotRunnable as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    out = {"account_id": acc.id, "name": acc.name}
    return out if activated is None else {**out, "activated": activated}


@router.get("/compare")
def compare(request: Request, s: SessionDep, include_all: bool = False,
            kind: Literal["DAY", "INVESTING"] = "INVESTING"):
    return compare_rows(s, include_all=include_all, today=today_of(request), kind=kind)


@router.get("/claude/scorecard")
def claude_scorecard(request: Request, s: SessionDep):
    return scorecard(s, today_of(request))


@router.get("/claude/actions")
def claude_actions(s: SessionDep, limit: int = Query(50, ge=1, le=500),
                   offset: int = Query(0, ge=0), account_id: int | None = None):
    return list_actions(s, limit=limit, offset=offset, account_id=account_id)
