"""The daily run for one market date, and catch-up over every missed run day.

Each day is processed in date order: fetch FX and bars, fill pending orders (sells, then
buys by rank), process stops, generate signals, snapshot the account. A day that ended
OK is never processed again, so re-running a day cannot duplicate fills, signals or
snapshots; PARTIAL and FAILED days are retried by the next catch-up.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.app_settings import get_app_settings
from invstr.calendar import is_run_day, latest_completed_session, run_days
from invstr.data.store import ensure_bars, ensure_fx
from invstr.data.types import BarSource
from invstr.engine.signals import generate_signals, universe
from invstr.models import Order, Position, Run, Symbol
from invstr.paper.orders import fill_orders_for
from invstr.paper.stops import process_stops
from invstr.paper.valuation import snapshot

log = logging.getLogger(__name__)

FX_SYMBOL = "USD.CAD"


class RunLock:
    """Process-wide guard so the scheduler and a manual trigger never run days concurrently."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        """Non-blocking: True if acquired, False if a run is already in progress."""
        return self._lock.acquire(blocking=False)

    def release(self) -> None:
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()


RUN_LOCK = RunLock()


def _utcnow() -> datetime:
    """Run timestamps are stored as naive UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


def _day_symbols(s: Session) -> list[Symbol]:
    """Universe (watchlists) + symbols of open positions + symbols of pending orders."""
    ids = {sym.id for sym in universe(s)}
    ids |= set(s.scalars(select(Position.symbol_id).where(Position.status == "OPEN")))
    ids |= set(s.scalars(select(Order.symbol_id).where(Order.status == "PENDING")))
    if not ids:
        return []
    return list(s.scalars(select(Symbol).where(Symbol.id.in_(ids)).order_by(Symbol.id)))


def run_day(s: Session, d: date, sources: list[BarSource], *, late: bool) -> Run:
    """Process market date `d`; returns its Run. Commits on success.

    Market data (FX, bars) is committed as it is fetched, so the write lock is never held
    across network calls and a retry need not refetch. The ledger work (fills, stops,
    signals, snapshot) and the Run row commit together in one short transaction. On any
    error that transaction is rolled back, a FAILED Run is written, and the error re-raised.
    """
    if not is_run_day(d):
        raise ValueError(f"{d} is not a run day")
    done = s.scalar(
        select(Run).where(Run.market_date == d, Run.status == "OK").order_by(Run.id).limit(1)
    )
    if done is not None:
        return done

    started = _utcnow()
    used: list[dict] = []
    try:
        fx = ensure_fx(s, d, sources)
        s.commit()
        used.append({"symbol": FX_SYMBOL, "source": fx.source})
        missing: list[str] = []
        for sym in _day_symbols(s):
            r = ensure_bars(s, sym, d, sources)
            s.commit()
            used.append({"symbol": sym.ticker,
                         "source": r.source or (None if r.missing else "cache")})
            if r.missing:
                missing.append(sym.ticker)

        settings = get_app_settings(s)
        fill_orders_for(s, d, fx, settings)
        process_stops(s, d, settings, fx)
        generate_signals(s, d, late=late)
        snapshot(s, d, fx)

        problems = []
        if missing:
            problems.append(f"missing bars: {', '.join(missing)}")
        if fx.stale:
            problems.append(f"stale FX rate from {fx.rate_date.isoformat()}")
        run = Run(
            market_date=d, started_at=started, finished_at=_utcnow(),
            status="PARTIAL" if problems else "OK", sources=used, late=late,
            missing_symbols=missing, message="; ".join(problems),
        )
        s.add(run)
        s.commit()
        return run
    except Exception as e:
        s.rollback()
        log.exception("run for %s failed", d)
        try:
            s.add(Run(
                market_date=d, started_at=started, finished_at=_utcnow(), status="FAILED",
                sources=used, late=late, missing_symbols=[],
                message=f"{type(e).__name__}: {e}",
            ))
            s.commit()
        except Exception:
            s.rollback()
            log.exception("could not record FAILED run for %s", d)
        raise


def days_to_run(s: Session, now: datetime) -> list[date]:
    """Run days from the day after the last OK run through the latest completed session.

    PARTIAL and FAILED days after the last OK run fall inside the window, so they are
    retried. With no OK run ever, the window starts at the first attempted day; with no
    run at all, only the latest completed session runs (no backfill of history).
    Days older than the newest OK run are never revisited.
    """
    latest = latest_completed_session(now)
    if latest is None:
        return []
    last_ok = s.scalar(select(func.max(Run.market_date)).where(Run.status == "OK"))
    if last_ok is not None:
        start = last_ok + timedelta(days=1)
    else:
        first = s.scalar(select(func.min(Run.market_date)))
        start = first if first is not None else latest
    return run_days(start, latest)


def _ran_on_time(s: Session, d: date) -> bool:
    return s.scalar(select(Run.id).where(
        Run.market_date == d, Run.status != "FAILED", Run.late.is_(False)).limit(1)) is not None


def catch_up(session_factory: Callable[[], Session], now: datetime,
             sources: list[BarSource]) -> list[Run]:
    """Run every outstanding day in ascending order, each in its own session.

    All but the last day are late (unless the day already ran on time and is being
    retried). Stops at the first FAILED day so later days never run before it. Returns []
    without doing anything if another catch-up is in progress.
    """
    if not RUN_LOCK.acquire():
        log.info("catch-up skipped: a run is already in progress")
        return []
    try:
        with session_factory() as s:
            days = days_to_run(s, now)
        out: list[Run] = []
        for i, d in enumerate(days):
            with session_factory() as s:
                late = i < len(days) - 1 and not _ran_on_time(s, d)
                try:
                    out.append(run_day(s, d, sources, late=late))
                except Exception as e:  # noqa: BLE001 -- run_day logged and recorded it
                    failed = s.scalar(select(Run).where(
                        Run.market_date == d, Run.status == "FAILED").order_by(Run.id.desc())
                        .limit(1))
                    out.append(failed or Run(market_date=d, status="FAILED", late=late,
                                             message=f"{type(e).__name__}: {e}"))
                    break
        return out
    finally:
        RUN_LOCK.release()
