"""Outside data cache for the stock page. A part (company, analysts, news, related) is read
from `outside_cache`; on a miss or after its TTL a single background thread per (stock, part)
fetches it from Yahoo and writes the row with its own session. Callers never wait: they get
202 loading, then 200 with data, or 200 unavailable when the fetch failed (retried after the
TTL). The old row stays until the new fetch replaces it."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from invstr.models import OutsideCache, Symbol

log = logging.getLogger(__name__)

PARTS = ("company", "analysts", "news", "related")
TTL = {"company": 86400, "analysts": 86400, "related": 86400, "news": 1800}


def _yahoo_fetchers() -> dict[str, Callable]:
    from invstr.data import yahoo_outside as y

    return {"company": y.fetch_company, "analysts": y.fetch_analysts, "news": y.fetch_news,
            "related": y.fetch_related}


FETCH_DEADLINE = 10.0  # seconds; yfinance has no global timeout, so the budget is enforced here
_fetchers: dict[str, Callable] | None = None
_lock = threading.Lock()
_inflight: dict[tuple[int, str], threading.Thread] = {}


def set_fetchers(fns: dict[str, Callable] | None) -> None:
    """Tests inject fakes (`fn(symbol) -> payload`); None restores Yahoo."""
    global _fetchers
    _fetchers = fns


def _fetcher(part: str) -> Callable:
    return (_fetchers if _fetchers is not None else _yahoo_fetchers())[part]


def _naive_utc(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None) if now.tzinfo else now


def wait_idle(timeout: float = 5.0) -> None:
    """Block until every background fetch has finished (tests)."""
    with _lock:
        threads = list(_inflight.values())
    for t in threads:
        t.join(timeout)


def _run_with_deadline(fn: Callable, sym, deadline: float | None = None):
    """Run fn(sym) in a daemon thread; past the deadline the part fails (the stuck call may
    finish in the background and is ignored)."""
    box: dict = {}

    def target():
        try:
            box["value"] = fn(sym)
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    th = threading.Thread(target=target, name="outside-fetch", daemon=True)
    th.start()
    limit = FETCH_DEADLINE if deadline is None else deadline
    th.join(limit)
    if th.is_alive():
        raise TimeoutError(f"no answer within {limit:g} s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _work(session_factory, symbol_id: int, part: str, at: datetime) -> None:
    try:
        payload, ok = {}, False
        try:
            with session_factory() as s:
                sym = s.get(Symbol, symbol_id)
                if sym is not None:
                    s.expunge(sym)
            if sym is not None:
                payload, ok = _run_with_deadline(_fetcher(part), sym), True
        except Exception as e:  # noqa: BLE001 - any failure means unavailable until the TTL passes
            log.warning("outside %s for symbol %s failed: %s", part, symbol_id, e)
        try:
            with session_factory() as s:
                row = s.get(OutsideCache, (symbol_id, part))
                if row is None:
                    s.add(OutsideCache(symbol_id=symbol_id, part=part, payload=payload,
                                       fetched_at=at, ok=ok))
                else:
                    row.payload, row.fetched_at, row.ok = payload, at, ok
                s.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("outside %s for symbol %s not saved: %s", part, symbol_id, e)
    finally:
        with _lock:
            _inflight.pop((symbol_id, part), None)


def _start(session_factory, symbol_id: int, part: str, at: datetime) -> None:
    with _lock:
        if (symbol_id, part) in _inflight:
            return
        t = threading.Thread(target=_work, args=(session_factory, symbol_id, part, at),
                             name=f"outside-{part}", daemon=True)
        _inflight[(symbol_id, part)] = t
    t.start()


def get_part(session_factory, s: Session, symbol_id: int, part: str,
             now: datetime) -> tuple[int, dict]:
    at = _naive_utc(now)
    row = s.get(OutsideCache, (symbol_id, part))
    if row is not None and at - row.fetched_at < timedelta(seconds=TTL[part]):
        if row.ok:
            return 200, {"status": "ok", "fetched_at": row.fetched_at.isoformat() + "Z",
                         "data": row.payload}
        return 200, {"status": "unavailable"}
    _start(session_factory, symbol_id, part, at)
    return 202, {"status": "loading"}
