"""Strategies (CRUD, test accounts) and the cross-account comparison."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from invstr.accounts import (
    create_account,
    set_account_strategies,
    unique_account_name,
    update_account,
)
from invstr.api.deps import SessionDep, today_of
from invstr.api.schemas import (
    StrategyCreateBody,
    StrategyTestBody,
    StrategyUpdateBody,
    jsonable,
)
from invstr.app_settings import get_app_settings
from invstr.services.strategies import compare_rows, strategy_row, strategy_rows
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
def list_strategies(request: Request, s: SessionDep, archived: bool = False):
    return strategy_rows(s, archived=archived, today=today_of(request))


def _one(request, s, strategy_id: int) -> dict:
    return jsonable(strategy_row(s, get_strategy(s, strategy_id), today_of(request)))


@router.post("/strategies", status_code=201)
def new_strategy(body: StrategyCreateBody, request: Request, s: SessionDep):
    try:
        st = create_strategy(s, name=body.name, definition=body.definition,
                             watchlist_ids=body.watchlist_ids)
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
    try:
        st = get_strategy(s, strategy_id)
    except LookupError as e:
        raise _not_found(e) from e
    if st.archived:
        raise HTTPException(409, "this strategy is archived; restore it first")
    if not st.active:
        raise HTTPException(409, "this strategy is paused; resume it first")
    cash_cad = body.starting_cash_cad or get_app_settings(s).starting_cash_cad
    try:
        acc = create_account(s, unique_account_name(s, body.name or st.name),
                             platform="Paper test", starting_cash_cad=cash_cad,
                             on=today_of(request))
        set_account_strategies(s, acc.id, [st.id])
        update_account(s, acc.id, auto_trade=True)
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return {"account_id": acc.id, "name": acc.name}


@router.get("/compare")
def compare(request: Request, s: SessionDep, include_all: bool = False):
    return compare_rows(s, include_all=include_all, today=today_of(request))
