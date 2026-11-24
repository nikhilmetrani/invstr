"""Day trading: the live page, bracket orders, scans and replays."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, Request, Response

from invstr.api.deps import SessionDep, now_of, today_of
from invstr.api.schemas import BracketBody, DayReplayBody, jsonable
from invstr.day.live import live_state
from invstr.day.orders import cancel_day_order, place_bracket, sell_now
from invstr.day.replay import replay_day, run_replay, start_replay
from invstr.models import DayReplay, Symbol
from invstr.replays.common import ALREADY_RUNNING, BUSY, delete_replay, stop_replay
from invstr.services.day import (
    order_view,
    preview_bracket,
    replay_detail,
    replay_rows,
    require_day,
    scan_rows,
)

router = APIRouter(prefix="/api/day")
_START_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


def _utc_naive(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None)


def _day(s, account_id: int) -> int:
    """The day account's id: 404 when unknown, 422 for another kind of account."""
    try:
        require_day(s, account_id)
    except LookupError:
        raise HTTPException(404, "account not found") from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return account_id


@router.get("/accounts/{account_id}/live")
def live(account_id: int, request: Request, s: SessionDep):
    _day(s, account_id)
    return jsonable(live_state(s, account_id, now=now_of(request)))


@router.post("/accounts/{account_id}/orders/preview")
def preview(account_id: int, body: BracketBody, request: Request, s: SessionDep):
    """What the bracket would cost and risk, or why it is refused. Never writes."""
    _day(s, account_id)
    try:
        return jsonable(preview_bracket(s, account_id, body.to_request(),
                                        at=_utc_naive(now_of(request))))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/accounts/{account_id}/orders", status_code=201)
def place(account_id: int, body: BracketBody, request: Request, s: SessionDep):
    _day(s, account_id)
    try:
        order = place_bracket(s, account_id, body.to_request(), at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # a limit the account sets, or an invalid ticket
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return order_view(order, s.get(Symbol, order.symbol_id))


@router.delete("/accounts/{account_id}/orders/{order_id}", status_code=204)
def cancel(account_id: int, order_id: int, request: Request, s: SessionDep):
    _day(s, account_id)
    try:
        cancel_day_order(s, account_id, order_id, at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # no longer pending
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return Response(status_code=204)


@router.post("/accounts/{account_id}/positions/{position_id}/sell", status_code=201)
def sell(account_id: int, position_id: int, request: Request, s: SessionDep):
    """Sell the whole position on the next bar."""
    _day(s, account_id)
    try:
        order = sell_now(s, account_id, position_id, at=_utc_naive(now_of(request)))
    except LookupError as e:
        s.rollback()
        raise HTTPException(404, str(e)) from e
    except ValueError as e:  # closed, or a sell is already waiting
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return order_view(order, s.get(Symbol, order.symbol_id))


@router.get("/scans")
def scans(request: Request, s: SessionDep, date: date | None = None):
    return scan_rows(s, date or today_of(request))


@router.get("/replays")
def replays(s: SessionDep):
    return replay_rows(s)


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
            run_replay(state.session_factory, replay_id, state.replay_sources,
                       daily_sources=state.replay_daily_sources, clock=state.clock)
        except Exception as e:  # run_replay records its own failures; this covers the rest
            logger.exception("replay %s thread failed", replay_id)
            _mark_failed(state.session_factory, replay_id, e)

    threading.Thread(target=work, name=f"replay-{replay_id}", daemon=True).start()


@router.post("/replays", status_code=201)
def new_replay(body: DayReplayBody, request: Request, s: SessionDep):
    with _START_LOCK:  # the one-at-a-time check and the commit are one step
        try:
            rep = start_replay(s, body.strategy_id, days=body.days, account_id=body.account_id,
                               today=today_of(request),
                               sources=request.app.state.replay_sources)
        except LookupError as e:
            s.rollback()
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            s.rollback()
            raise HTTPException(409 if str(e) == ALREADY_RUNNING else 422, str(e)) from e
        s.commit()
    launch_replay(request.app.state, rep.id)
    return jsonable(replay_detail(s, rep.id))


@router.post("/replays/{replay_id}/stop")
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


@router.get("/replays/{replay_id}")
def replay(replay_id: int, s: SessionDep):
    try:
        return jsonable(replay_detail(s, replay_id))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/replays/{replay_id}/days/{day}")
def replay_trades(replay_id: int, day: date, s: SessionDep):
    try:
        return jsonable(replay_day(s, replay_id, day))
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.delete("/replays/{replay_id}", status_code=204)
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
