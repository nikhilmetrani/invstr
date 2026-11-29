"""The live loop (spec 3.2, 3.6) and the live page's state (spec 3.7).

`DayLive.tick` runs every minute on weekdays from 09:30 to 16:30 Toronto, under its own
DAY_LOCK (never the daily run's RUN_LOCK, so imports, watchlist backfills and Claude's writes
keep working). Each tick:

1. fetches the session's bars of every stock any DAY account watches (`watch_list`: its stocks
   in its strategies' markets, plus its positions and pending orders) and keeps
   those completed and newer than the stock's last processed minute. Each stock keeps to one
   source a day: the first that returned bars for it, falling back to another only when that
   one fails (one DATA event the first time). A stock no source serves while others are
   served gets one DATA event a day; when no stock is served, prices are out (see below).
   A source that can batch (IBKR's `fetch_minutes_many`) gets all its stocks of the tick over
   one connection; when that connection fails, the source is skipped for the rest of the tick
   (its stocks fall back one by one) and one DATA event notes the outage. Events found while
   fetching are logged after it, so nothing is written while a source is waited on;
2. processes each new minute in time order, one transaction per minute and account: the
   minute's bars are stored, then `run_minute` runs for every DAY account (id order) on the
   bars it watches. A stock's minute is buy-eligible when it is within 3 minutes of that
   stock's newest bar this tick, except while catching up after a price outage or clearing a
   restart's backlog (the first tick after a start, for a stock more than 3 minutes behind):
   then its minutes only settle fills, stops, targets, sell rules and the close, since nobody
   could have bought on them in time. An account whose minute fails is rolled back for that
   minute only (one DATA event a day per account) and the loop moves on;
3. then, within a 20-second budget continued on later ticks: the morning scan of the markets
   accounts with the scan on need, investing or day, also when there is no DAY account (once
   its markets' first 5 minutes of bars can be stored; again for a market an account needs
   later) and backfilling previous sessions for relative volume (up to 14; at least one
   when a strategy uses gap_pct, for the previous close);
4. after a market's close (plus the data delay), sweeps every account's positions and pending
   orders in that market's stocks through `close_session`, so a stock with no final bar is
   still sold at the close.

If no source serves any watched stock: one DATA event ("Prices unavailable since 10:42; new
buys paused"); when prices return, the missed minutes are processed in order with exits only
and a DATA event says so.

Progress is kept in the settings row `day_live_progress:<date>` (JSON): per stock the last
processed minute ("through", naive-UTC ISO) and its pinned source, the markets scanned, when
prices stopped ("down_since"), which markets were swept ("closed"), the latest bars' source,
and which stocks' source switch or missing prices were noted. A restart continues from it. A
stock seen for the first time mid-day has its earlier bars stored, not processed. Network
calls happen with nothing written and uncommitted, so the loop never holds SQLite's write
lock while waiting on a source.

Bars arrive late when prices are delayed (15 minutes without a data package). The delay is
taken as 15 minutes unless the latest bar is less than 10 minutes old.
"""

from __future__ import annotations

import json
import logging
import time as time_mod
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invstr import direction
from invstr.account_stocks import scanned_markets
from invstr.accounts import day_settings, get_account
from invstr.calendar import TORONTO, exchange_open, session_close_ts, session_open_ts
from invstr.data.store import last_close_on_or_before
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    COLUMNS,
    IntradaySource,
    MinuteBar,
    load_minutes,
    local_date,
    store_minutes,
)
from invstr.day.engine import MinuteContext, close_session, run_minute, sell_at_close_applies
from invstr.day.events import log
from invstr.day.limits import (
    LossUnknown,
    buys_on,
    daily_loss,
    day_bounds,
    latest_price,
    open_count,
)
from invstr.day.scan import (
    MARKET_CURRENCY,
    day_stocks,
    day_strategies,
    definition,
    fetch_days,
    needed_markets,
    previous_sessions,
    run_scan,
    scan_rows,
    stored_days,
    symbol_ref,
    watch_list,
)
from invstr.engine.daily_run import RunLock
from invstr.models import (
    Account,
    DayEvent,
    DayOrder,
    IntradayBar,
    Position,
    SettingKV,
    Strategy,
    Symbol,
    Trade,
)
from invstr.money import qty_str
from invstr.paper.cash import balances, locked_collateral

logger = logging.getLogger(__name__)

DAY_LOCK = RunLock()
START, END = time(9, 30), time(16, 30)
MINUTE = timedelta(minutes=1)
BUY_WINDOW = timedelta(minutes=3)
ASSUMED_DELAY = timedelta(minutes=15)
DELAYED_AFTER = timedelta(minutes=10)
MAX_HISTORY_DAYS = 14
BACKGROUND_BUDGET = 20.0  # seconds a tick may spend on the scan and history backfill
MAX_MINUTES_PER_TICK = 30  # minutes processed in one tick; a longer backlog goes on next tick
PROGRESS_PREFIX = "day_live_progress:"
CURRENCIES = ("USD", "CAD")
EVENTS_SHOWN = 200
FAILED = "Couldn't process"


def _utc(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None)


def _hhmm(ts: datetime) -> str:
    return ts.replace(tzinfo=UTC).astimezone(TORONTO).strftime("%H:%M")


def _session_open_at(ccy: str, day: date, now_utc: datetime) -> bool:
    close = session_close_ts(ccy, day)
    return close is not None and now_utc < close


def _iso(ts: datetime | None) -> str | None:
    return None if ts is None else ts.isoformat()


def is_delayed(latest: datetime | None, now_utc: datetime) -> bool:
    """Bars are delayed when the latest is 10 minutes old or more (or none was seen yet)."""
    return latest is None or now_utc - latest >= DELAYED_AFTER


def _delay(latest: datetime | None, now_utc: datetime) -> timedelta:
    return ASSUMED_DELAY if is_delayed(latest, now_utc) else timedelta(0)


@dataclass
class Progress:
    through: dict[int, datetime] = field(default_factory=dict)
    sources: dict[int, str] = field(default_factory=dict)  # pinned source per stock
    scanned: list[str] = field(default_factory=list)  # markets scanned (or tried) today
    down_since: datetime | None = None
    closed: list[str] = field(default_factory=list)
    source: str | None = None
    switched: list[int] = field(default_factory=list)  # stocks whose source switch was noted
    missing: list[int] = field(default_factory=list)  # stocks whose missing prices were noted
    down: list[str] = field(default_factory=list)  # batch sources whose outage was noted

    @property
    def latest(self) -> datetime | None:
        return max(self.through.values(), default=None)


def _key(day: date) -> str:
    return f"{PROGRESS_PREFIX}{day.isoformat()}"


def load_progress(s: Session, day: date) -> Progress:
    row = s.get(SettingKV, _key(day))
    if row is None:
        return Progress()
    raw = json.loads(row.value)
    down = raw.get("down_since")
    return Progress(through={int(k): datetime.fromisoformat(v)
                             for k, v in raw.get("through", {}).items()},
                    sources={int(k): v for k, v in raw.get("sources", {}).items()},
                    scanned=[m for m in raw.get("scanned") or [] if m in ("US", "CA")],
                    down_since=None if down is None else datetime.fromisoformat(down),
                    closed=list(raw.get("closed", [])), source=raw.get("source"),
                    switched=list(raw.get("switched", [])),
                    missing=list(raw.get("missing", [])),
                    down=list(raw.get("down", [])))


def save_progress(s: Session, day: date, p: Progress) -> None:
    """Upsert the day's row and drop other days' rows. Flushes."""
    value = json.dumps({"through": {str(k): v.isoformat() for k, v in p.through.items()},
                        "sources": {str(k): v for k, v in p.sources.items()},
                        "scanned": p.scanned, "down_since": _iso(p.down_since),
                        "closed": p.closed, "source": p.source, "switched": p.switched,
                        "missing": p.missing, "down": p.down})
    key = _key(day)
    s.execute(delete(SettingKV).where(SettingKV.key.like(f"{PROGRESS_PREFIX}%"),
                                      SettingKV.key != key))
    row = s.get(SettingKV, key)
    if row is None:
        s.add(SettingKV(key=key, value=value))
    else:
        row.value = value
    s.flush()


def rel_volume_days(strategies: list[Strategy]) -> int:
    """The most previous sessions any strategy's rel_volume looks at (max 14)."""
    days = 0
    for st in strategies:
        d = definition(st)
        for c in [*d.buy_all, *d.sell_any]:
            for op in (c.left, c.right):
                if op is not None and op.indicator == "rel_volume":
                    days = max(days, op.params["days"])
    return min(days, MAX_HISTORY_DAYS)


def uses_gap(strategies: list[Strategy]) -> bool:
    """Whether any strategy's rules use gap_pct (it needs the previous session's close)."""
    for st in strategies:
        d = definition(st)
        for c in [*d.buy_all, *d.sell_any]:
            if any(op is not None and op.indicator == "gap_pct" for op in (c.left, c.right)):
                return True
    return False


def _frame(stored: pd.DataFrame, bars: list[MinuteBar], source: str) -> pd.DataFrame:
    """Stored session bars plus the new ones (which win on equal ts)."""
    if not bars:
        return stored
    new = pd.DataFrame([(b.open, b.high, b.low, b.close, b.volume, source) for b in bars],
                       columns=COLUMNS, index=pd.DatetimeIndex([b.ts for b in bars], name="ts"))
    both = new if stored.empty else pd.concat([stored, new])
    return both[~both.index.duplicated(keep="last")].sort_index()


def symbol_history(s: Session, day: date, sym: Symbol, days: int
                   ) -> tuple[pd.DataFrame | None, float | None]:
    """The stock's stored previous sessions (up to `days`, for relative volume; None when no
    day is wanted) and the previous session's close (gap %): its last stored intraday bar,
    else the latest daily close before `day`. Shared by the live loop and replays."""
    prev = previous_sessions(sym.currency, day, max(days, 1))
    wanted = prev[:days]
    start = day_bounds(day)[0]
    history = load_minutes(s, sym.id, day_bounds(wanted[-1])[0], start) if wanted else None
    last = s.scalar(select(IntradayBar.close).where(
        IntradayBar.symbol_id == sym.id, IntradayBar.ts >= day_bounds(prev[0])[0],
        IntradayBar.ts < day_bounds(prev[0])[1]).order_by(IntradayBar.ts.desc()).limit(1))
    if last is None:
        bar = last_close_on_or_before(s, sym.id, day - timedelta(days=1))
        last = None if bar is None else bar.close
    return history, last


def minute_context(minute: datetime, bars: dict[int, MinuteBar], frames: dict[int, pd.DataFrame],
                   history: dict[int, pd.DataFrame | None], prev_close: dict[int, float | None],
                   *, stocks: dict[int, set[int]], close_ts: dict[int, datetime],
                   symbols: dict[int, Symbol],
                   short_stocks: dict[int, set[int]] | None = None) -> MinuteContext:
    """The `run_minute` context for `minute`'s bars: each stock's session frame cut at the
    minute, its history and previous close. Shared by the live loop and replays."""
    return MinuteContext(
        day_frames={sid: frames[sid][frames[sid].index <= minute] for sid in bars},
        history={sid: history.get(sid) for sid in bars},
        prev_close={sid: prev_close.get(sid) for sid in bars},
        stocks=stocks, close_ts=close_ts, symbols=symbols, short_stocks=short_stocks)


def close_market(s: Session, account_id: int, currency: str, close: datetime) -> None:
    """A market's close for an account: `close_session` for each of its stocks in that market
    with an OPEN position or a PENDING order due by the close. A stock whose final bar was
    processed is already settled, so this only reaches the others. Only flushes."""
    settings = day_settings(s, account_id)
    held = set(s.scalars(select(Position.symbol_id).join(
        Symbol, Symbol.id == Position.symbol_id).where(
        Position.account_id == account_id, Position.status == "OPEN",
        Symbol.currency == currency)))
    held |= set(s.scalars(select(DayOrder.symbol_id).join(
        Symbol, Symbol.id == DayOrder.symbol_id).where(
        DayOrder.account_id == account_id, DayOrder.status == "PENDING",
        DayOrder.fill_after <= close, Symbol.currency == currency)))
    for sid in sorted(held):
        close_session(s, account_id, sid, close_ts=close, last_bar=None, settings=settings)


@dataclass
class _Fetched:
    bars: dict[int, tuple[list[MinuteBar], str]]  # completed session bars and their source
    failed: dict[int, str]  # stocks no source served -> why
    notes: list[tuple[int | None, str]] = field(default_factory=list)  # DATA events to log


def _fetch_from(src: IntradaySource, refs: dict[int, SymbolRef], day: date,
                broken: dict[str, str]) -> dict[int, list[MinuteBar] | SourceUnavailable]:
    """Bars of the stocks from one source: one batch (one connection) when the source can
    (`fetch_minutes_many`), else one call per stock. A failed batch breaks the source for
    the rest of the tick (`broken`: name -> why)."""
    if src.name in broken:
        return dict.fromkeys(refs, SourceUnavailable(broken[src.name]))
    many = getattr(src, "fetch_minutes_many", None)
    if many is not None:
        try:
            got = many(list(refs.values()), day)
        except SourceUnavailable as e:
            broken[src.name] = str(e)
            return dict.fromkeys(refs, e)
        return {sid: got.get(ref, []) for sid, ref in refs.items()}
    out: dict[int, list[MinuteBar] | SourceUnavailable] = {}
    for sid, ref in refs.items():
        try:
            out[sid] = src.fetch_minutes(ref, day)
        except SourceUnavailable as e:
            out[sid] = e
    return out


class DayLive:
    """The live loop. `clock` returns an aware datetime; `sources` are intraday sources in
    order of preference (IBKR, then Yahoo); `monotonic` times the background budget."""

    def __init__(self, session_factory: Callable[[], Session], sources: list[IntradaySource],
                 *, clock: Callable[[], datetime],
                 monotonic: Callable[[], float] = time_mod.monotonic):
        self.session_factory = session_factory
        self.sources = sources
        self.clock = clock
        self.monotonic = monotonic
        self._started = False  # a tick has processed minutes since this loop was made
        self._day: date | None = None
        self._history: dict[int, pd.DataFrame | None] = {}
        self._prev_close: dict[int, float | None] = {}
        self._backfilled: set[int] = set()
        self._backlog: set[str] = set()  # currencies with minutes left over by this tick's cap

    def tick(self) -> None:
        """One minute of the loop; returns at once if a tick is still running."""
        if not DAY_LOCK.acquire():
            return
        try:
            self._tick(self.clock())
        finally:
            DAY_LOCK.release()

    def _tick(self, now: datetime) -> None:
        local = now.astimezone(TORONTO)
        day = local.date()
        if not START <= local.time() <= END:
            return
        open_ccys = [c for c in CURRENCIES if exchange_open(c, day)]
        if not open_ccys:
            return
        if self._day != day:
            self._day, self._history, self._prev_close = day, {}, {}
            self._backfilled = set()
        now_utc = _utc(now)
        self._backlog = set()
        with self.session_factory() as s:
            accounts = list(s.scalars(select(Account.id).where(Account.kind == "DAY")
                                      .order_by(Account.id)))
            # Without DAY accounts the tick still runs the scan investing accounts may need.
            p = load_progress(s, day)
            pending = [c for c in open_ccys if c not in p.closed]
            if not pending:
                return
            strategies = day_strategies(s)
            # An overdue scan comes first: it is quick, it adds today's picks to what the
            # accounts watch, and the minute catch-up below can take a while.
            spent = self._scan_due(s, day, now_utc, p, open_ccys)
            watches = {a: set(watch_list(s, a, day)) for a in accounts}
            syms = {sid: s.get(Symbol, sid) for sid in sorted(set().union(*watches.values()))}
            syms = {sid: sym for sid, sym in syms.items() if sym.currency in pending}
            if syms:
                self._minutes(s, day, now_utc, accounts, p, pending, strategies, watches, syms)
            self._started = True
            self._background(s, day, strategies, syms, spent)
            self._sweep(s, day, now_utc, accounts, p, pending)

    # --- history (storage only here; the network part is in the background budget) -----

    def _load_history(self, s: Session, day: date, sid: int, sym: Symbol, days: int) -> None:
        self._history[sid], self._prev_close[sid] = symbol_history(s, day, sym, days)

    def _backfill(self, s: Session, day: date, sid: int, sym: Symbol, days: int,
                  fetch: int) -> None:
        """Fetch the previous sessions (up to `fetch`: the `days` of history, or at least one
        for a gap strategy's previous close) the stock lacks, best effort; store them, commit
        and reload its history."""
        wanted = previous_sessions(sym.currency, day, fetch) if fetch else []
        have = stored_days(s, sid, wanted)
        got = fetch_days(self.sources, symbol_ref(sym), [d for d in wanted if d not in have])
        for bars, src in got:
            store_minutes(s, sid, bars, src)
        s.commit()
        self._backfilled.add(sid)
        if got:
            self._load_history(s, day, sid, sym, days)

    def _scan_due(self, s: Session, day: date, now_utc: datetime, p: Progress,
                  open_ccys: list[str]) -> bool:
        """The scan of the markets needed and due (and not yet scanned or tried). True when
        the scan spent the tick's background budget."""
        first_open = min(session_open_ts(c, day) for c in open_ccys)
        due = first_open + 5 * MINUTE + _delay(p.latest, now_utc)
        have = scanned_markets(s, day)
        markets = [m for m in needed_markets(s, day) if m not in p.scanned and m not in have
                   and _session_open_at(MARKET_CURRENCY[m], day, now_utc)]  # not once it's over
        if not markets or now_utc < due:
            return False
        deadline = self.monotonic() + BACKGROUND_BUDGET
        s.commit()  # nothing pending while the scan waits on the network
        run_scan(s, self.sources, day=day, at=now_utc, markets=markets)
        p.scanned += markets
        save_progress(s, day, p)
        s.commit()
        return self.monotonic() >= deadline

    def _background(self, s: Session, day: date, strategies: list[Strategy],
                    syms: dict[int, Symbol], spent: bool) -> None:
        """History backfill until the budget is spent (at least one step); what's left
        continues on the next tick."""
        if spent:
            return
        deadline = self.monotonic() + BACKGROUND_BUDGET
        days = rel_volume_days(strategies)
        fetch = max(days, 1) if uses_gap(strategies) else days
        for sid, sym in syms.items():
            if sid in self._backfilled:
                continue
            self._backfill(s, day, sid, sym, days, fetch)
            if self.monotonic() >= deadline:
                return

    # --- bars ---------------------------------------------------------------------------

    def _fetch(self, day: date, now_utc: datetime, p: Progress,
               syms: dict[int, Symbol]) -> _Fetched:
        """Completed session bars per stock from its pinned source first, then the others in
        order. Stocks are fetched a source at a time, in batches where the source can (IBKR:
        one connection per tick). Writes nothing: the DATA events to log come back in
        `notes`, for after the fetching."""
        out = _Fetched({}, {})
        orders = {sid: sorted(self.sources, key=lambda src: src.name != p.sources.get(sid))
                  for sid in syms}
        errors: dict[int, list[str]] = defaultdict(list)
        broken: dict[str, str] = {}
        tried: set[str] = set()
        served: dict[int, tuple[list[MinuteBar], str]] = {}
        step = 0
        while orders:
            by_src: dict[str, tuple[IntradaySource, dict[int, SymbolRef]]] = {}
            for sid, order in orders.items():
                src = order[step] if step < len(order) else None
                if src is not None:
                    by_src.setdefault(src.name, (src, {}))[1][sid] = symbol_ref(syms[sid])
            if not by_src:
                break
            tried |= set(by_src)
            for src, refs in by_src.values():
                for sid, got in _fetch_from(src, refs, day, broken).items():
                    if isinstance(got, SourceUnavailable):
                        errors[sid].append(str(got))
                    elif got:
                        served[sid] = (got, src.name)
                    else:
                        errors[sid].append(f"{src.name}: no bars")
            orders = {sid: o for sid, o in orders.items() if sid not in served}
            step += 1
        for name, why in broken.items():
            if name not in p.down:
                p.down.append(name)
                out.notes.append((None, (f"No prices from {name} ({why}); "
                                         f"other sources are used until it is back")))
        p.down = [n for n in p.down if n in broken or n not in tried]  # back once it answers
        for sid, sym in syms.items():
            if sid not in served:
                out.failed[sid] = "; ".join(errors[sid]) or "no intraday sources"
                continue
            bars, src = served[sid]
            pinned = p.sources.get(sid)
            if pinned is None:
                p.sources[sid] = src
            elif src != pinned and sid not in p.switched:
                p.switched.append(sid)
                out.notes.append((sid, (f"{sym.ticker}: no prices from {pinned}; "
                                        f"using {src} until it is back")))
            open_, close = session_open_ts(sym.currency, day), session_close_ts(sym.currency, day)
            out.bars[sid] = ([b for b in bars if open_ <= b.ts < close
                              and b.ts + MINUTE <= now_utc], src)
        return out

    def _minutes(self, s: Session, day: date, now_utc: datetime, accounts: list[int],
                 p: Progress, pending: list[str], strategies: list[Strategy],
                 watches: dict[int, set[int]], syms: dict[int, Symbol]) -> None:
        days = rel_volume_days(strategies)
        for sid, sym in syms.items():
            if sid not in self._prev_close:
                self._load_history(s, day, sid, sym, days)
        got = self._fetch(day, now_utc, p, syms)
        for sid, text in got.notes:
            log(s, at=now_utc.replace(second=0, microsecond=0), kind="DATA", symbol_id=sid,
                text=text)
        first_open = min(session_open_ts(c, day) for c in pending)
        expected = p.latest is not None or now_utc >= first_open + ASSUMED_DELAY + 3 * MINUTE
        if not got.bars:
            if got.failed and expected and p.down_since is None:
                p.down_since = (p.latest + MINUTE) if p.latest else now_utc.replace(
                    second=0, microsecond=0)
                log(s, at=p.down_since, kind="DATA",
                    text=f"Prices unavailable since {_hhmm(p.down_since)}; new buys paused")
            save_progress(s, day, p)
            s.commit()
            return
        if expected:
            for sid, why in got.failed.items():
                if sid not in p.missing:
                    p.missing.append(sid)
                    log(s, at=now_utc.replace(second=0, microsecond=0), kind="DATA",
                        symbol_id=sid, text=f"No prices for {syms[sid].ticker} ({why}); "
                                            f"it is skipped until they return")

        # New bars per stock. A stock without a marker (first seen mid-day): bars up to the
        # latest processed minute are stored only.
        catching_up = p.down_since is not None
        latest = p.latest
        new: dict[datetime, dict[int, MinuteBar]] = defaultdict(dict)
        fresh: dict[int, list[MinuteBar]] = {}
        buy_from: dict[int, datetime] = {}  # stock -> its first buy-eligible minute
        for sid, (bars, src) in got.bars.items():
            mark = p.through.get(sid)
            if mark is None and latest is not None:
                old = [b for b in bars if b.ts <= latest]
                if old:
                    store_minutes(s, sid, old, src)
                    p.through[sid] = max(b.ts for b in old)
                mark = latest
            fresh[sid] = [b for b in bars if mark is None or b.ts > mark]
            if not fresh[sid]:
                continue
            for b in fresh[sid]:
                new[b.ts][sid] = b
            newest = fresh[sid][-1].ts
            behind = newest - (mark if mark is not None else fresh[sid][0].ts - MINUTE)
            if not catching_up and (self._started or behind <= BUY_WINDOW):
                buy_from[sid] = newest - BUY_WINDOW
        save_progress(s, day, p)
        s.commit()
        if not new:
            return

        start = day_bounds(day)[0]
        frames = {sid: _frame(load_minutes(s, sid, start, now_utc), fresh[sid], src)
                  for sid, (_, src) in got.bars.items()}
        stocks = {acc: day_stocks(s, acc, day, direction.LONG) for acc in accounts}
        short_stocks = {acc: day_stocks(s, acc, day, direction.SHORT) for acc in accounts}
        close_ts = {sid: session_close_ts(sym.currency, day) for sid, sym in syms.items()}
        every = sorted(new)
        # The cap applies while any market is open; after the last close the whole backlog is
        # processed now (the loop stops at 16:30) so the sweep can flatten it. A closed
        # market's leftovers wait in `_backlog` (its sweep too) until then.
        capped = any(now_utc < close_ts[sid] for sid in got.bars)  # any market still open
        todo = every[:MAX_MINUTES_PER_TICK] if capped else every  # the rest: next tick
        self._backlog = {syms[sid].currency for m in every[len(todo):] for sid in new[m]}
        for minute in todo:
            bars_m = new[minute]
            for sid, b in bars_m.items():
                store_minutes(s, sid, [b], got.bars[sid][1])
            s.commit()
            ctx = minute_context(minute, bars_m, frames, self._history, self._prev_close,
                                 stocks=stocks, close_ts=close_ts, symbols=syms,
                                 short_stocks=short_stocks)
            buyable = {sid for sid in bars_m if sid in buy_from and minute >= buy_from[sid]}
            for acc in accounts:
                mine = {sid: b for sid, b in bars_m.items() if sid in watches[acc]}
                if mine:
                    self._run_account(s, acc, minute, mine, sorted(watches[acc]), ctx,
                                      buyable, syms)
            for sid in bars_m:
                p.through[sid] = minute
            save_progress(s, day, p)
            s.commit()

        used = {got.bars[sid][1] for m in new.values() for sid in m}
        p.source = "ibkr" if used == {"ibkr"} else "yahoo"
        if catching_up and len(todo) == len(new):
            minutes = sorted(new)
            first = min(p.down_since, minutes[0])  # the whole outage, not just the last tick's part
            count = int((minutes[-1] - first) / MINUTE) + 1
            log(s, at=minutes[-1], kind="DATA",
                text=f"Prices back; {count} missed minutes ({_hhmm(first)}–"
                     f"{_hhmm(minutes[-1])}) processed in order, no new buys on them")
            p.down_since = None
        save_progress(s, day, p)
        s.commit()

    def _run_account(self, s: Session, account_id: int, minute: datetime,
                     bars: dict[int, MinuteBar], watch: list[int], ctx: MinuteContext,
                     buyable: set[int], syms: dict[int, Symbol]) -> None:
        """`run_minute` for one account, committed; on an error its work for this minute is
        rolled back, the error logged (one DATA event a day per account) and the loop goes on."""
        try:
            run_minute(s, account_id, minute=minute, bars=bars, watch=watch, context=ctx,
                       buy_symbols=buyable & set(bars))
            s.commit()
        except Exception as e:
            s.rollback()
            tickers = ", ".join(syms[sid].ticker for sid in sorted(bars))
            logger.exception("day live: %s at %s for account %s failed", tickers,
                             _hhmm(minute), account_id)
            start, end = day_bounds(local_date(minute))
            if s.scalar(select(DayEvent.id).where(
                    DayEvent.account_id == account_id, DayEvent.kind == "DATA",
                    DayEvent.text.like(f"{FAILED}%"), DayEvent.ts >= start,
                    DayEvent.ts < end).limit(1)) is None:
                name = get_account(s, account_id).name
                log(s, at=minute, kind="DATA", account_id=account_id,
                    text=f"{FAILED} {tickers} at {_hhmm(minute)} for {name}: {e}")
            s.commit()

    def _sweep(self, s: Session, day: date, now_utc: datetime, accounts: list[int],
               p: Progress, pending: list[str]) -> None:
        """After a market's close plus the data delay: `close_session` for every account's
        stocks of that market with OPEN positions or orders due by the close. A stock whose
        final bar was processed is already settled, so this only reaches the others."""
        delay = _delay(p.latest, now_utc)
        for ccy in pending:
            close = session_close_ts(ccy, day)
            if now_utc < close + delay + MINUTE or ccy in self._backlog:
                continue  # not yet, or minutes of the day are still waiting their turn
            for acc in accounts:
                close_market(s, acc, ccy, close)
            p.closed.append(ccy)
            save_progress(s, day, p)
            s.commit()


# --- the live page ------------------------------------------------------------------------


def _money(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def _cash(s: Session, account_id: int) -> dict[str, str]:
    """Cash per currency less the collateral open shorts lock (short proceeds are not cash)."""
    locked = locked_collateral(s, account_id=account_id)
    return {c: str(v - locked[c]) for c, v in balances(s, account_id=account_id).items()}


def live_state(s: Session, account_id: int, *, now: datetime) -> dict:
    """The live page's data for a DAY account at `now` (aware). Amounts are decimal strings,
    times naive-UTC ISO with a Toronto "HH:MM" next to them; events newest first."""
    now_utc = _utc(now)
    day = now.astimezone(TORONTO).date()
    p = load_progress(s, day)
    as_of = p.latest
    settings = day_settings(s, account_id)
    try:
        loss = daily_loss(s, account_id, day=day, at=now_utc, settings=settings)
        pnl, used, limit = loss.pnl_cad, max(-loss.pnl_cad, Decimal(0)), loss.limit_cad
    except LossUnknown:
        pnl = used = limit = None
    return {
        "as_of": _iso(as_of),
        "as_of_local": None if as_of is None else _hhmm(as_of),
        "delayed": as_of is not None and is_delayed(as_of, now_utc),
        "source": p.source,
        "pnl_cad": _money(pnl),
        "limits": {
            "daily_loss": {"used": _money(used), "limit": _money(limit)},
            "trades": {"used": buys_on(s, account_id, day),
                       "limit": settings.max_trades_per_day},
            "open": {"used": open_count(s, account_id), "limit": settings.max_open_positions},
        },
        "cash": _cash(s, account_id),
        "sell_at_close": sell_at_close_applies(settings, day),
        "positions": _positions(s, account_id, now_utc),
        "trades": _trades(s, account_id, day),
        "scan": scan_rows(s, day),
        "events": _events(s, account_id),
    }


def _positions(s: Session, account_id: int, now_utc: datetime) -> list[dict]:
    out = []
    for pos, sym, st_name in s.execute(
            select(Position, Symbol, Strategy.name)
            .join(Symbol, Symbol.id == Position.symbol_id)
            .outerjoin(Strategy, Strategy.id == Position.strategy_id)
            .where(Position.account_id == account_id, Position.status == "OPEN")
            .order_by(Position.id)):
        last = latest_price(s, sym.id, now_utc)
        out.append({
            "id": pos.id, "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "strategy_id": pos.strategy_id, "strategy": st_name, "shares": qty_str(pos.shares),
            "entry": str(pos.avg_cost), "last": _money(last), "stop": _money(pos.stop_price),
            "target": _money(pos.target_price),
            "direction": pos.direction,
            "pnl": None if last is None else str(direction.unrealized(
                pos.direction, pos.shares, pos.avg_cost, last)),
            "opened_at": _iso(pos.opened_at),
        })
    return out


def _trades(s: Session, account_id: int, day: date) -> list[dict]:
    out = []
    for t, sym in s.execute(
            select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
            .join(Symbol, Symbol.id == Position.symbol_id)
            .where(Position.account_id == account_id,
                   Trade.side.in_(direction.CLOSING_SIDES), Trade.fill_date == day)
            .order_by(Trade.filled_at, Trade.id)):
        out.append({
            "id": t.id, "at": _iso(t.filled_at), "filled_at": _iso(t.filled_at),
            "time": None if t.filled_at is None else _hhmm(t.filled_at),
            "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency, "side": t.side,
            "shares": qty_str(t.shares), "buy": _money(t.avg_cost), "sell": str(t.price),
            "reason": t.reason, "pnl": _money(t.realized_pnl),
        })
    return out


def _events(s: Session, account_id: int) -> list[dict]:
    """The last 200 events of the account and the loop's own (scan, data), newest first."""
    return [{"id": e.id, "at": _iso(e.ts), "time": _hhmm(e.ts), "kind": e.kind, "text": e.text,
             "symbol_id": e.symbol_id, "strategy_id": e.strategy_id}
            for e in s.scalars(select(DayEvent).where(
                (DayEvent.account_id == account_id) | DayEvent.account_id.is_(None))
                .order_by(DayEvent.id.desc()).limit(EVENTS_SHOWN))]
