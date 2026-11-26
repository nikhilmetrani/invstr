"""Live price and today's change for one stock, or a batch of them.

While the stock's session is open, the price is the latest stored 1-minute close of the day
(Toronto date of `now`), else an on-demand 1-minute fetch (Yahoo only, cached for 60 s, never
stored: the live loop owns `intraday_bars`), else the latest daily close. Outside trading hours
it is the last closing price: the day's daily bar, else the day's last stored minute (labelled a
close), else the latest daily close. `prev_close` is
the raw daily close before the price's day, and `change_pct` the move against it."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.calendar import TORONTO, session_close_ts, session_open_ts
from invstr.data.types import SymbolRef
from invstr.day.data import MinuteBar
from invstr.day.limits import day_bounds
from invstr.models import Bar, IntradayBar, Symbol
from invstr.money import cash, px

CACHE_TTL = 60.0
BAR_WINDOW_DAYS = 14

EXTENDED_DEADLINE = 4.0  # seconds; quotes are on the request path, so shorter than outside data

Fetcher = Callable[[Symbol, date], list[MinuteBar]]
ExtendedFetcher = Callable[[Symbol], dict | None]


def _yahoo_fetch(sym: Symbol, day: date) -> list[MinuteBar]:
    from invstr.day.yahoo_intraday import YahooIntraday

    return YahooIntraday().fetch_minutes(
        SymbolRef(sym.ticker, sym.currency, sym.exchange, sym.con_id), day)


def _yahoo_extended(sym: Symbol) -> dict | None:
    import yfinance as yf

    from invstr.data.yahoo import yahoo_symbol
    from invstr.services.outside import _run_with_deadline

    ref = SymbolRef(sym.ticker, sym.currency, sym.exchange, sym.con_id)

    def info(_sym) -> dict:
        return dict(yf.Ticker(yahoo_symbol(ref)).info or {})

    return _run_with_deadline(info, sym, EXTENDED_DEADLINE)


_fetcher: Fetcher = _yahoo_fetch
_extended_fetcher: ExtendedFetcher = _yahoo_extended
# symbol id -> (fetched at, Yahoo info dict or None when the fetch failed)
_ext_cache: dict[int, tuple[float, dict | None]] = {}
_ext_inflight: dict[int, threading.Lock] = {}
_clock: Callable[[], float] = time.monotonic
_lock = threading.Lock()
# symbol id -> (fetched at, the day's latest bar or None when the fetch failed or was empty)
_cache: dict[int, tuple[float, MinuteBar | None]] = {}


def set_fetcher(fn: Fetcher | None) -> None:
    """Replace the on-demand fetcher (tests); None restores Yahoo. Clears the cache."""
    global _fetcher
    _fetcher = fn or _yahoo_fetch
    clear_cache()


def set_extended_fetcher(fn: ExtendedFetcher | None) -> None:
    """Replace the extended-hours fetcher (tests); None restores Yahoo. Clears the cache."""
    global _extended_fetcher
    _extended_fetcher = fn or _yahoo_extended
    clear_cache()


def clear_cache() -> None:
    with _lock:
        _cache.clear()
        _ext_cache.clear()
        _ext_inflight.clear()
        _inflight.clear()


def market_open(currency: str, now: datetime) -> bool:
    """Whether the stock's exchange session is on at `now` (aware); false on holidays."""
    day = now.astimezone(TORONTO).date()
    at = now.astimezone(UTC).replace(tzinfo=None)
    opens, closes = session_open_ts(currency, day), session_close_ts(currency, day)
    return bool(opens and closes and opens <= at < closes)


_inflight: dict[int, threading.Lock] = {}  # per-symbol: one fetch at a time for a stock


def _fresh(entry: tuple[float, MinuteBar | None] | None, max_age: float = CACHE_TTL) -> bool:
    return entry is not None and _clock() - entry[0] < max_age


def _cached(symbol_id: int) -> tuple[bool, MinuteBar | None]:
    """A cache entry up to twice the TTL old (the preview must not drop to the close between
    two polls); never waits on a fetch."""
    with _lock:
        entry = _cache.get(symbol_id)
    return (True, entry[1]) if _fresh(entry, 2 * CACHE_TTL) else (False, None)


def _on_demand(sym: Symbol, day: date, now: datetime) -> MinuteBar | None:
    """The day's latest fetched bar at or before `now`. Concurrent requests for one stock share
    a single call (a per-symbol lock); the global lock is never held across the network. A
    failure is cached like a result."""
    at = now.astimezone(UTC).replace(tzinfo=None)
    with _lock:
        guard = _inflight.setdefault(sym.id, threading.Lock())
    with guard:
        with _lock:
            entry = _cache.get(sym.id)
        if _fresh(entry):
            return entry[1]
        try:
            bars = [b for b in _fetcher(sym, day) if b.ts <= at]
            bar = max(bars, key=lambda b: b.ts) if bars else None
        except Exception:  # noqa: BLE001 -- any failure falls back to the close
            bar = None
        with _lock:
            _cache[sym.id] = (_clock(), bar)
        return bar


def _extended_info(sym: Symbol, fetch: bool) -> dict | None:
    """Yahoo's market state and pre/post fields, cached 60 s (a failure is cached too). Without
    `fetch` only a cache entry up to twice the TTL old is used."""
    if not fetch:
        with _lock:
            entry = _ext_cache.get(sym.id)
        return entry[1] if _fresh(entry, 2 * CACHE_TTL) else None
    with _lock:
        guard = _ext_inflight.setdefault(sym.id, threading.Lock())
    with guard:
        with _lock:
            entry = _ext_cache.get(sym.id)
        if _fresh(entry):
            return entry[1]
        try:
            info = _extended_fetcher(sym)
        except Exception:  # noqa: BLE001 -- any failure falls back to the local clock
            info = None
        with _lock:
            _ext_cache[sym.id] = (_clock(), info)
        return info


_STATES = {"PRE": "PRE", "PREPRE": "PRE", "POST": "POST", "POSTPOST": "POST",
           "REGULAR": "REGULAR", "CLOSED": "CLOSED"}


def _last_session(currency: str, day: date, now: datetime) -> tuple[date, datetime] | None:
    """The latest session day on or before `day` whose close has passed at `now`, with its
    close (naive UTC)."""
    at = now.astimezone(UTC).replace(tzinfo=None)
    for back in range(8):
        d = day - timedelta(days=back)
        close = session_close_ts(currency, d)
        if close and close <= at:
            return d, close
    return None


def _num(v) -> Decimal | None:
    try:
        d = Decimal(str(v))
    except (ArithmeticError, ValueError):
        return None
    return px(d) if d.is_finite() and d > 0 else None


def _epoch(v) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(v), UTC).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _extended(info: dict | None, stored: tuple[date, Decimal] | None, last: tuple[date, datetime] | None,
              now: datetime) -> tuple[str | None, dict | None, date | None]:
    """(market state, extended price, close day) from Yahoo's info. The change base is the
    stored close only when it is of the session that just closed (`last`); else Yahoo's regular
    price of that session (or, for PRE, its previous close). Without a trustworthy base, or with
    a stale or invalid extended price, the extended part is None."""
    state = _STATES.get(str((info or {}).get("marketState") or "").upper())
    if info is None or state is None:
        return None, None, None
    if state not in ("PRE", "POST") or last is None:
        return state, None, None
    last_day, last_close = last
    base = None
    if stored is not None and stored[0] == last_day:
        base = stored[1]
    else:
        when = _epoch(info.get("regularMarketTime"))
        if when is not None and when.replace(tzinfo=UTC).astimezone(TORONTO).date() == last_day:
            base = _num(info.get("regularMarketPrice"))
        if base is None and state == "PRE":
            base = _num(info.get("previousClose"))
    if base is None:
        return state, None, None
    key = "preMarket" if state == "PRE" else "postMarket"
    price, ts = _num(info.get(key + "Price")), _epoch(info.get(key + "Time"))
    at = now.astimezone(UTC).replace(tzinfo=None)
    if price is None or ts is None or ts < last_close or at - ts > timedelta(hours=24):
        return state, None, last_day
    return state, {"kind": state, "price": str(price), "change": str(cash(price - base)),
                   "change_pct": round(float(price / base * 100 - 100), 2),
                   "at": ts.replace(tzinfo=UTC).isoformat()}, last_day


def _bars(s: Session, ids: set[int], day: date) -> dict[int, list[tuple[date, float]]]:
    """Daily raw closes of the last BAR_WINDOW_DAYS up to `day`, oldest first, per symbol."""
    bars: dict[int, list[tuple[date, float]]] = {}
    for sid, d, close in s.execute(
            select(Bar.symbol_id, Bar.date, Bar.close)
            .where(Bar.symbol_id.in_(ids), Bar.date <= day,
                   Bar.date >= day - timedelta(days=BAR_WINDOW_DAYS))
            .order_by(Bar.symbol_id, Bar.date)):
        bars.setdefault(sid, []).append((d, close))
    return bars


def _stored(s: Session, ids: set[int], day: date, live: set[int]) -> dict[int, dict]:
    """Per symbol id, from stored data only: price, kind, at (naive UTC), prev_close (Decimals).
    For ids in `live` (session open now): the latest minute bar of `day`. For the rest, the last
    closing price: the daily bar of `day`, else the day's last minute as a close, else the latest
    daily close on or before `day`."""
    out: dict[int, dict] = {}
    if not ids:
        return out
    lo, hi = day_bounds(day)
    last = (select(IntradayBar.symbol_id.label("sid"), func.max(IntradayBar.ts).label("ts"))
            .where(IntradayBar.symbol_id.in_(ids), IntradayBar.ts >= lo, IntradayBar.ts < hi)
            .group_by(IntradayBar.symbol_id).subquery())
    for sid, ts, close in s.execute(
            select(IntradayBar.symbol_id, IntradayBar.ts, IntradayBar.close)
            .join(last, (IntradayBar.symbol_id == last.c.sid) & (IntradayBar.ts == last.c.ts))):
        out[sid] = {"price": px(close), "kind": "minute", "at": ts, "day": day}
    bars = _bars(s, ids, day)
    for sid in ids:
        rows = bars.get(sid, [])
        if sid not in live and sid in out:
            if rows and rows[-1][0] == day:
                del out[sid]  # the day's own close below
            else:
                out[sid].update(kind="close", at=None)
        if sid not in out and rows:
            d, close = rows[-1]
            out[sid] = {"price": px(close), "kind": "close", "at": None, "day": d}
        if sid in out:
            before = [c for d, c in rows if d < out[sid]["day"]]
            out[sid]["prev_close"] = px(before[-1]) if before else None
    return out


def _live(s: Session, ids: set[int], day: date, now: datetime) -> tuple[set[int], dict[int, str]]:
    """The ids whose session is open at `now` (only when `day` is today), and each id's currency."""
    ccy = {sid: c for sid, c in s.execute(
        select(Symbol.id, Symbol.currency).where(Symbol.id.in_(ids)))} if ids else {}
    today = day == now.astimezone(TORONTO).date()
    opened = {c: today and market_open(c, now) for c in set(ccy.values())}
    return {sid for sid, c in ccy.items() if opened[c]}, ccy


def stored_quotes(s: Session, symbol_ids, day: date, now: datetime) -> dict[int, dict]:
    """Price fields (`price`, `price_kind`, `price_at`, `prev_close`, `change_pct`) from stored
    data as of Toronto date `day`; every id is present."""
    ids = set(symbol_ids)
    live, _ = _live(s, ids, day, now)
    raw = _stored(s, ids, day, live)
    keys = ("price", "price_kind", "price_at", "prev_close", "change_pct")
    out = {}
    for sid in ids:
        q = _shape("", raw.get(sid), False)
        out[sid] = {k: q[k] for k in keys}
    return out


def _shape(sym_ccy: str, raw: dict | None, open_now: bool) -> dict:
    out = {"price": None, "price_kind": None, "price_at": None, "prev_close": None,
           "change_pct": None, "currency": sym_ccy, "market_open": open_now,
           "extended": None, "market_state": "REGULAR" if open_now else "CLOSED",
           "close_at": None}
    if raw is None:
        return out
    price, prev = raw["price"], raw.get("prev_close")
    out.update(price=str(price), price_kind=raw["kind"],
               price_at=raw["at"].replace(tzinfo=UTC).isoformat() if raw["at"] else None,
               prev_close=str(prev) if prev is not None else None)
    if prev:
        out["change_pct"] = round(float(price / prev * 100 - 100), 2)
    return out


def quotes_for(s: Session, symbol_ids, now: datetime) -> dict[int, dict]:
    """Stored-data quotes (no fetch) for a batch of symbols, keyed by id; every id is present
    (all Nones when there is no price)."""
    ids = set(symbol_ids)
    day = now.astimezone(TORONTO).date()
    live, ccy = _live(s, ids, day, now)
    raw = _stored(s, ids, day, live)
    return {sid: _shape(ccy.get(sid, ""), raw.get(sid), sid in live) for sid in ids}


def quote(s: Session, symbol_id: int, now: datetime, *, fetch: bool = True,
          extended: bool = False) -> dict:
    """The stock's price, its previous close and today's change. Raises LookupError for an
    unknown symbol. With `fetch` a stock with no stored minute bar is fetched on demand while
    its market is open; without, a still-fresh earlier fetch is used but nothing is requested.
    With `extended` (the stock page) outside the session, Yahoo is asked for the pre-market or
    after-hours price (`extended`, `market_state`, `close_at`); never while the market is open."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError("symbol not found")
    day = now.astimezone(TORONTO).date()
    open_now = market_open(sym.currency, now)
    raw = _stored(s, {sym.id}, day, {sym.id} if open_now else set()).get(sym.id)
    if (raw is None or raw["kind"] != "minute") and open_now:
        if fetch:
            bar = _on_demand(sym, day, now)
        else:
            hit, bar = _cached(sym.id)
            bar = bar if hit else None
        if bar is not None:
            earlier = [c for d, c in _bars(s, {sym.id}, day).get(sym.id, []) if d < day]
            before = px(earlier[-1]) if earlier else None
            raw = {"price": px(bar.close), "kind": "minute", "at": bar.ts, "day": day,
                   "prev_close": before}
    out = _shape(sym.currency, raw, open_now)
    closes = [d for d, _ in _bars(s, {sym.id}, day).get(sym.id, []) if open_now is False or d < day]
    out["close_at"] = closes[-1].isoformat() if closes else None
    if extended and not open_now and sym.currency != "CAD":
        last = _last_session(sym.currency, day, now)
        stored = ((raw["day"], raw["price"]) if raw is not None and raw["kind"] in ("close", "minute")
                  else None)
        state, ext, close_day = _extended(_extended_info(sym, fetch), stored, last, now)
        if state is not None:
            out["market_state"], out["extended"] = state, ext
            if close_day is not None:
                out["close_at"] = close_day.isoformat()
    return out
