"""Replays of day and investment strategies: start, list, stop, delete and drill down."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response

from invstr.api.deps import SessionDep, today_of
from invstr.api.schemas import ReplayBody, jsonable
from invstr.day.replay import run_replay
from invstr.models import DayReplay
from invstr.paper.replay import run_invest_replay
from invstr.replays.common import ALREADY_RUNNING, BUSY, delete_replay, stop_replay
from invstr.services.replays import (
    CHOICE_ARGS,
    replay_day,
    replay_detail,
    replay_month,
    replay_positions_view,
    replay_rows,
    start_any_replay,
)

router = APIRouter(prefix="/api/replays")
_START_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


@router.get("")
def replays(s: SessionDep, kind: Literal["DAY", "INVESTING"] | None = None):
    return replay_rows(s, kind)


def _mark_failed(session_factory, replay_id: int, error: Exception) -> None:
    try:
        with session_factory() as s:
            rep = s.get(DayReplay, replay_id)
            if rep is not None and rep.status in BUSY:
                rep.status, rep.message = "FAILED", str(error) or type(error).__name__
                rep.finished_at = datetime.now(UTC).replace(tzinfo=None)
                s.commit()
    except Exception:
        logger.exception("could not mark replay %s failed", replay_id)


def launch_replay(state, replay_id: int) -> None:
    """Run the replay in a daemon thread with its own sessions."""
    def work():
        try:
            with state.session_factory() as s:
                kind = s.get(DayReplay, replay_id).kind
            if kind == "INVESTING":
                run_invest_replay(state.session_factory, replay_id,
                                  daily_sources=state.replay_daily_sources, clock=state.clock)
            else:
                run_replay(state.session_factory, replay_id, state.replay_sources,
                           daily_sources=state.replay_daily_sources, clock=state.clock)
        except Exception as e:  # the runners record their own failures; this covers the rest
            logger.exception("replay %s thread failed", replay_id)
            _mark_failed(state.session_factory, replay_id, e)

    threading.Thread(target=work, name=f"replay-{replay_id}", daemon=True).start()


@router.post("", status_code=201)
def new_replay(body: ReplayBody, request: Request, s: SessionDep):
    with _START_LOCK:  # the one-at-a-time check and the commit are one step
        try:
            rep = start_any_replay(
                s, body.strategy_id, today=today_of(request),
                sources=request.app.state.replay_sources, days=body.days, months=body.months,
                stocks=body.stocks, cash_cad=body.cash_cad, cash_usd=body.cash_usd,
                account_id=body.account_id,
                **{k: getattr(body, k) for k in CHOICE_ARGS})
        except LookupError as e:
            s.rollback()
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            s.rollback()
            raise HTTPException(409 if str(e) == ALREADY_RUNNING else 422, str(e)) from e
        s.commit()
    launch_replay(request.app.state, rep.id)
    return jsonable(replay_detail(s, rep.id))


@router.post("/{replay_id}/stop")
def stop(replay_id: int, s: SessionDep):
    """Ask a running replay to stop; prices it fetched are kept."""
    try:
        stop_replay(s, replay_id)
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # not running
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return jsonable(replay_detail(s, replay_id))


@router.get("/{replay_id}")
def replay(replay_id: int, s: SessionDep):
    try:
        return jsonable(replay_detail(s, replay_id))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/{replay_id}/days/{day}")
def replay_trades(replay_id: int, day: date, s: SessionDep):
    try:
        return jsonable(replay_day(s, replay_id, day))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/{replay_id}/months/{month}")
def replay_month_trades(replay_id: int, month: str, s: SessionDep):
    try:
        return jsonable(replay_month(s, replay_id, month))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{replay_id}/positions")
def replay_positions(replay_id: int, s: SessionDep):
    try:
        return jsonable(replay_positions_view(s, replay_id))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.delete("/{replay_id}", status_code=204)
def remove_replay(replay_id: int, s: SessionDep):
    try:
        delete_replay(s, replay_id)
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # still running
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return Response(status_code=204)
