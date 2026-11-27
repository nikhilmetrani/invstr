"""Outside data cache for the stock page. A part (company, analysts, news, related) is read
from `outside_cache`; on a miss or after its TTL a single background thread per (stock, part)
fetches it from Yahoo and writes the row with its own session. Callers never wait: they get
202 loading, then 200 with data, or 200 unavailable when the fetch failed (retried after the
TTL). The old row stays until a new fetch succeeds; an expired good row is still served
(status ok, old fetched_at) while the refresh runs, and a failed refresh is not retried for
5 minutes. When Yahoo has no related list, stocks already stored with the same industry fill in."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.data.yahoo import slug_for
from invstr.models import Bar, OutsideCache, Symbol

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
RETRY_AFTER_FAILURE = timedelta(minutes=5)
_failed: dict[tuple[int, str], datetime] = {}  # refresh failures kept over an older good row
RELATED_MAX = 5
SPARK_BARS = 22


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


def _company_industry(s: Session, symbol_id: int) -> str | None:
    row = s.get(OutsideCache, (symbol_id, "company"))
    ind = row.payload.get("industry") if row is not None and row.ok and row.payload else None
    return ind if isinstance(ind, str) and ind else None


def related_from_cache(s: Session, symbol_id: int) -> list[dict]:
    """Stocks stored in invstr whose cached company profile has this stock's industry, most
    recent bar volume first; price, change and a 1-month spark come from stored bars. Empty
    when this stock's profile isn't cached."""
    industry = _company_industry(s, symbol_id)
    if industry is None:
        return []
    ranked = []
    rows = s.scalars(select(OutsideCache).where(
        OutsideCache.part == "company", OutsideCache.ok.is_(True),
        OutsideCache.symbol_id != symbol_id)).all()
    for r in rows:
        if (r.payload or {}).get("industry") != industry:
            continue
        bars = s.execute(select(Bar.close, Bar.volume).where(Bar.symbol_id == r.symbol_id)
                         .order_by(Bar.date.desc()).limit(SPARK_BARS)).all()
        if not bars:
            continue
        ranked.append((bars[0].volume, r.symbol_id, [b.close for b in reversed(bars)]))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for _, sid, closes in ranked[:RELATED_MAX]:
        other = s.get(Symbol, sid)
        if other is None:
            continue
        change = round((closes[-1] / closes[-2] - 1) * 100, 2) \
            if len(closes) > 1 and closes[-2] else None
        out.append({"ticker": other.ticker, "currency": other.currency,
                    "exchange": other.exchange, "name": other.name,
                    "slug": slug_for(other.ticker, other.currency, other.exchange),
                    "price": round(closes[-1], 4), "change_pct": change,
                    "spark": [round(c, 4) for c in closes]})
    return out


def _fetch_part(session_factory, symbol_id: int, part: str):
    with session_factory() as s:
        sym = s.get(Symbol, symbol_id)
        if sym is not None:
            s.expunge(sym)
    if sym is None:
        raise LookupError("unknown symbol")
    payload, error = None, None
    try:
        payload = _run_with_deadline(_fetcher(part), sym)
    except Exception as e:  # noqa: BLE001
        error = e
    if part == "related" and not payload:
        with session_factory() as s:
            payload = related_from_cache(s, symbol_id)
        if payload:
            return payload
    if error is not None:
        raise error
    return payload


def _work(session_factory, symbol_id: int, part: str, at: datetime) -> None:
    try:
        payload, ok = {}, False
        try:
            payload, ok = _fetch_part(session_factory, symbol_id, part), True
        except Exception as e:  # noqa: BLE001 - any failure means unavailable until the TTL passes
            log.warning("outside %s for symbol %s failed: %s", part, symbol_id, e)
        try:
            with session_factory() as s:
                row = s.get(OutsideCache, (symbol_id, part))
                if not ok and row is not None and row.ok:
                    _failed[(symbol_id, part)] = at  # keep the older good payload
                    return
                _failed.pop((symbol_id, part), None)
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
    failed = _failed.get((symbol_id, part))
    if not (failed is not None and timedelta(0) <= at - failed < RETRY_AFTER_FAILURE):
        _start(session_factory, symbol_id, part, at)
    if row is not None and row.ok:  # expired but good: serve it while the refresh runs
        return 200, {"status": "ok", "fetched_at": row.fetched_at.isoformat() + "Z",
                     "data": row.payload}
    return 202, {"status": "loading"}
