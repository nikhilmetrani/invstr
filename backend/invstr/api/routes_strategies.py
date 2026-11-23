"""Strategies (CRUD, test accounts) and the cross-account comparison."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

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
from invstr.models import (
    Account,
    AccountSnapshot,
    AccountStrategy,
    Position,
    Strategy,
    Symbol,
    Trade,
)
from invstr.paper.metrics import cumulative_returns, max_drawdown, pct, trade_stats
from invstr.paper.valuation import account_value, fx_on_or_before, holdings_value_cad
from invstr.strategies import (
    StrategyInUse,
    StrategyLocked,
    archive_strategy,
    create_strategy,
    delete_strategy,
    duplicate_strategy,
    get_strategy,
    is_locked,
    restore_strategy,
    update_strategy,
)

router = APIRouter(prefix="/api")


def _not_found(e: LookupError) -> HTTPException:
    return HTTPException(404, str(e))


def _open_value_cad(s, positions: list[Position], d: date) -> Decimal | None:
    """Market value in CAD of `positions` at the latest USD rate; None if a USD one has no rate."""
    fx = fx_on_or_before(s, d)
    held = [(p, p.shares, s.get(Symbol, p.symbol_id).currency) for p in positions]
    return holdings_value_cad(s, held, d, None if fx is None else fx.rate)


def _trades(s, *where) -> list[Trade]:
    return list(s.scalars(select(Trade).join(Position, Position.id == Trade.position_id)
                          .where(*where).order_by(Trade.id)))


def _strategy_row(s, st: Strategy, today: date) -> dict:
    accounts = s.execute(
        select(Account.id, Account.name).join(AccountStrategy, AccountStrategy.account_id == Account.id)
        .where(AccountStrategy.strategy_id == st.id).order_by(Account.id)).all()
    open_pos = list(s.scalars(select(Position).where(
        Position.strategy_id == st.id, Position.status == "OPEN")))
    return {"id": st.id, "name": st.name, "definition": st.definition,
            "watchlist_ids": st.watchlist_ids, "active": st.active, "archived": st.archived,
            "locked": is_locked(s, st.id),
            "accounts": [{"id": i, "name": n} for i, n in accounts],
            "stats": trade_stats(_trades(s, Position.strategy_id == st.id)),
            "open_value_cad": _open_value_cad(s, open_pos, today)}


@router.get("/strategies")
def list_strategies(request: Request, s: SessionDep, archived: bool = False):
    q = select(Strategy).where(Strategy.archived == archived).order_by(Strategy.id)
    today = today_of(request)
    return jsonable([_strategy_row(s, st, today) for st in s.scalars(q)])


def _one(request, s, strategy_id: int) -> dict:
    return jsonable(_strategy_row(s, get_strategy(s, strategy_id), today_of(request)))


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


def _compare_row(s, acc: Account) -> dict:
    snaps = list(s.scalars(select(AccountSnapshot).where(AccountSnapshot.account_id == acc.id)
                           .order_by(AccountSnapshot.date)))
    names = list(s.scalars(select(Strategy.name).join(
        AccountStrategy, AccountStrategy.strategy_id == Strategy.id)
        .where(AccountStrategy.account_id == acc.id).order_by(Strategy.id)))
    stats = trade_stats(_trades(s, Position.account_id == acc.id, Position.strategy_id.is_not(None)))
    row = {"account_id": acc.id, "name": acc.name, "strategies": names,
           "auto_trade": acc.auto_trade, "series": [], "return_pct": None,
           "max_drawdown_pct": None, "stats": stats, "invested_pct": None}
    if not snaps:
        return row
    series = cumulative_returns([(x.date, x.total_cad, x.net_deposits_cad) for x in snaps])
    last = snaps[-1]
    row["series"] = [{"date": d, "return_pct": pct(r)} for d, r in series]
    row["return_pct"] = pct(series[-1][1])
    row["max_drawdown_pct"] = max_drawdown(series)
    if last.total_cad > 0:
        try:
            v = account_value(s, last.date, account_id=acc.id)
            row["invested_pct"] = pct(v.holdings_cad / last.total_cad * 100)
        except RuntimeError:  # USD holdings and no stored rate
            pass
    return row


@router.get("/compare")
def compare(s: SessionDep, include_all: bool = False):
    q = select(Account).order_by(Account.id)
    if not include_all:
        q = q.where(Account.auto_trade.is_(True))
    return jsonable([_compare_row(s, a) for a in s.scalars(q)])
