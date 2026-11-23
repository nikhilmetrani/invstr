"""The live loop (spec 3.2, 3.6) and the live page's state (spec 3.7).

`DayLive.tick` runs every minute on weekdays from 09:30 to 16:30 Toronto, under its own
DAY_LOCK (never the daily run's RUN_LOCK, so imports, watchlist backfills and Claude's writes
keep working). Each tick:

1. fetches the session's bars of every stock any DAY account watches (`watch_list`) and keeps
   those completed and newer than the stock's last processed minute;
2. processes each new minute in time order, one transaction per minute: the minute's bars are
   stored, then `run_minute` runs for every DAY account (id order) on the bars it watches.
   Buys are evaluated only on the tick's newest minute: older ones (after a price outage, a
   restart or a late tick) settle fills, stops, targets, sell rules and the close, with no new
   buys, since nobody could have bought on them in time;
3. runs the morning scan once a day, once the first 5 minutes of bars can be stored;
4. after a market's close (plus the data delay), sweeps every account's positions and pending
   orders in that market's stocks through `close_session`, so a stock with no final bar is
   still sold at the close.

Progress is kept in the settings row `day_live_progress:<date>` (JSON): per stock the last
processed minute ("through", naive-UTC ISO), whether the scan ran, when prices stopped
("down_since"), which markets were swept ("closed") and the latest bars' source. A restart
continues from it. A stock seen for the first time mid-day has its earlier bars stored, not
processed. Network calls happen with nothing written and uncommitted, so the loop never holds
SQLite's write lock while waiting on a source.

Bars arrive late when prices are delayed (15 minutes without a data package). The delay is
taken as 15 minutes unless the latest bar is less than 10 minutes old.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invstr.accounts import day_settings
from invstr.calendar import TORONTO, exchange_open, session_close_ts, session_open_ts
from invstr.data.store import last_close_on_or_before
from invstr.data.types import SourceUnavailable
from invstr.day.data import (
    COLUMNS,
    IntradaySource,
    MinuteBar,
    fetch_with_fallback,
    load_minutes,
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
    day_strategies,
    definition,
    fetch_days,
    previous_sessions,
    run_scan,
    scan_picks,
    stored_days,
    symbol_ref,
    watch_list,
    watchlist_symbols,
)
from invstr.engine.daily_run import RunLock
from invstr.models import (
    Account,
    DayEvent,
    DayOrder,
    DayScan,
    IntradayBar,
    Position,
    SettingKV,
    Strategy,
    Symbol,
    Trade,
)
from invstr.money import cash, qty_str
from invstr.paper.cash import balances

DAY_LOCK = RunLock()
START, END = time(9, 30), time(16, 30)
MINUTE = timedelta(minutes=1)
ASSUMED_DELAY = timedelta(minutes=15)
DELAYED_AFTER = timedelta(minutes=10)
MAX_HISTORY_DAYS = 14
PROGRESS_PREFIX = "day_live_progress:"
CURRENCIES = ("USD", "CAD")
EVENTS_SHOWN = 200


def _utc(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None)


def _hhmm(ts: datetime) -> str:
    return ts.replace(tzinfo=UTC).astimezone(TORONTO).strftime("%H:%M")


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
    scanned: bool = False
    down_since: datetime | None = None
    closed: list[str] = field(default_factory=list)
    source: str | None = None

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
                    scanned=raw.get("scanned", False),
                    down_since=None if down is None else datetime.fromisoformat(down),
                    closed=list(raw.get("closed", [])), source=raw.get("source"))


def save_progress(s: Session, day: date, p: Progress) -> None:
    """Upsert the day's row and drop other days' rows. Flushes."""
    value = json.dumps({"through": {str(k): v.isoformat() for k, v in p.through.items()},
                        "scanned": p.scanned, "down_since": _iso(p.down_since),
                        "closed": p.closed, "source": p.source})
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


def _frame(stored: pd.DataFrame, bars: list[MinuteBar], source: str) -> pd.DataFrame:
    """Stored session bars plus the new ones (which win on equal ts)."""
    if not bars:
        return stored
    new = pd.DataFrame([(b.open, b.high, b.low, b.close, b.volume, source) for b in bars],
                       columns=COLUMNS, index=pd.DatetimeIndex([b.ts for b in bars], name="ts"))
    both = new if stored.empty else pd.concat([stored, new])
    return both[~both.index.duplicated(keep="last")].sort_index()


class DayLive:
    """The live loop. `clock` returns an aware datetime; `sources` are intraday sources in
    order of preference (IBKR, then Yahoo)."""

    def __init__(self, session_factory: Callable[[], Session], sources: list[IntradaySource],
                 *, clock: Callable[[], datetime]):
        self.session_factory = session_factory
        self.sources = sources
        self.clock = clock
        self._day: date | None = None
        self._history: dict[int, pd.DataFrame | None] = {}
        self._prev_close: dict[int, float | None] = {}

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
        now_utc = _utc(now)
        with self.session_factory() as s:
            accounts = list(s.scalars(select(Account.id).where(Account.kind == "DAY")
                                      .order_by(Account.id)))
            if not accounts:
                return
            p = load_progress(s, day)
            pending = [c for c in open_ccys if c not in p.closed]
            if not pending:
                return
            self._minutes(s, day, now_utc, accounts, p, pending)
            if not p.scanned and now_utc >= self._scan_due(day, open_ccys, p, now_utc):
                s.commit()  # nothing pending while the scan waits on the network
                run_scan(s, self.sources, day=day, at=now_utc)
                p.scanned = True
                save_progress(s, day, p)
                s.commit()
            self._sweep(s, day, now_utc, accounts, p, pending)

    def _scan_due(self, day: date, open_ccys: list[str], p: Progress,
                  now_utc: datetime) -> datetime:
        first_open = min(session_open_ts(c, day) for c in open_ccys)
        return first_open + 5 * MINUTE + _delay(p.latest, now_utc)

    def _ensure_history(self, s: Session, day: date, syms: dict[int, Symbol], days: int) -> None:
        """Once a day per stock: backfill up to `days` previous sessions it lacks (best effort)
        and load them (relative volume) and the previous close (gap %)."""
        for sid, sym in syms.items():
            if sid in self._prev_close:
                continue
            prev = previous_sessions(sym.currency, day, max(days, 1))
            wanted = prev[:days]
            have = stored_days(s, sid, wanted)
            got = fetch_days(self.sources, symbol_ref(sym), [d for d in wanted if d not in have])
            for bars, src in got:
                store_minutes(s, sid, bars, src)
            s.commit()
            start = day_bounds(day)[0]
            self._history[sid] = (load_minutes(s, sid, day_bounds(wanted[-1])[0], start)
                                  if wanted else None)
            last = s.scalar(select(IntradayBar.close).where(
                IntradayBar.symbol_id == sid, IntradayBar.ts >= day_bounds(prev[0])[0],
                IntradayBar.ts < day_bounds(prev[0])[1]).order_by(IntradayBar.ts.desc()).limit(1))
            if last is None:
                bar = last_close_on_or_before(s, sid, day - timedelta(days=1))
                last = None if bar is None else bar.close
            self._prev_close[sid] = last

    def _fetch(self, syms: dict[int, Symbol], day: date, now_utc: datetime
               ) -> tuple[dict[int, tuple[list[MinuteBar], str]], int]:
        """Completed session bars per stock, and how many stocks no source could serve."""
        out, failed = {}, 0
        for sid, sym in syms.items():
            try:
                bars, src = fetch_with_fallback(self.sources, symbol_ref(sym), day)
            except SourceUnavailable:
                failed += 1
                continue
            open_, close = session_open_ts(sym.currency, day), session_close_ts(sym.currency, day)
            out[sid] = ([b for b in bars if open_ <= b.ts < close and b.ts + MINUTE <= now_utc],
                        src)
        return out, failed

    def _minutes(self, s: Session, day: date, now_utc: datetime, accounts: list[int],
                 p: Progress, pending: list[str]) -> None:
        strategies = day_strategies(s)
        watches = {a: set(watch_list(s, a, day)) for a in accounts}
        syms = {sid: s.get(Symbol, sid) for sid in sorted(set().union(*watches.values()))}
        syms = {sid: sym for sid, sym in syms.items() if sym.currency in pending}
        if not syms:
            return
        self._ensure_history(s, day, syms, rel_volume_days(strategies))
        fetched, failed = self._fetch(syms, day, now_utc)
        if not fetched:
            first_open = min(session_open_ts(c, day) for c in pending)
            expected = p.latest is not None or now_utc >= first_open + ASSUMED_DELAY + 3 * MINUTE
            if failed and expected and p.down_since is None:
                p.down_since = (p.latest + MINUTE) if p.latest else now_utc.replace(
                    second=0, microsecond=0)
                log(s, at=p.down_since, kind="DATA",
                    text=f"Prices unavailable since {_hhmm(p.down_since)}; new buys paused")
                save_progress(s, day, p)
                s.commit()
            return

        # New bars per minute. A stock without a marker (first seen mid-day): bars up to the
        # latest processed minute are stored only.
        latest = p.latest
        new: dict[datetime, dict[int, MinuteBar]] = defaultdict(dict)
        fresh: dict[int, list[MinuteBar]] = {}
        for sid, (bars, src) in fetched.items():
            mark = p.through.get(sid)
            if mark is None and latest is not None:
                old = [b for b in bars if b.ts <= latest]
                if old:
                    store_minutes(s, sid, old, src)
                    p.through[sid] = max(b.ts for b in old)
                mark = latest
            fresh[sid] = [b for b in bars if mark is None or b.ts > mark]
            for b in fresh[sid]:
                new[b.ts][sid] = b
        save_progress(s, day, p)
        s.commit()
        if not new:
            return

        start = day_bounds(day)[0]
        frames = {sid: _frame(load_minutes(s, sid, start, now_utc), fresh[sid], src)
                  for sid, (_, src) in fetched.items()}
        picks = scan_picks(s, day, strategies)
        lists = {st.id: watchlist_symbols(s, st) for st in strategies}
        close_ts = {sid: session_close_ts(sym.currency, day) for sid, sym in syms.items()}
        newest = max(new)
        missed = sorted(new)[:-1] if p.down_since is not None else []
        for minute in sorted(new):
            bars_m = new[minute]
            for sid, b in bars_m.items():
                store_minutes(s, sid, [b], fetched[sid][1])
            buys = minute == newest
            ctx = MinuteContext(
                day_frames={sid: frames[sid][frames[sid].index <= minute] for sid in bars_m},
                history={sid: self._history.get(sid) for sid in bars_m},
                prev_close={sid: self._prev_close.get(sid) for sid in bars_m},
                scan=picks if buys else {}, watchlists=lists if buys else {},
                close_ts=close_ts, symbols=syms)
            for acc in accounts:
                mine = {sid: b for sid, b in bars_m.items() if sid in watches[acc]}
                if mine:
                    run_minute(s, acc, minute=minute, bars=mine, watch=sorted(watches[acc]),
                               context=ctx)
            for sid in bars_m:
                p.through[sid] = minute
            save_progress(s, day, p)
            s.commit()

        used = {fetched[sid][1] for m in new.values() for sid in m}
        p.source = "ibkr" if used == {"ibkr"} else "yahoo"
        if p.down_since is not None:
            text = "Prices back"
            if missed:
                text += (f"; {len(missed)} missed minutes ({_hhmm(missed[0])}–"
                         f"{_hhmm(missed[-1])}) processed in order, no new buys on them")
            log(s, at=newest, kind="DATA", text=text)
            p.down_since = None
        save_progress(s, day, p)
        s.commit()

    def _sweep(self, s: Session, day: date, now_utc: datetime, accounts: list[int],
               p: Progress, pending: list[str]) -> None:
        """After a market's close plus the data delay: `close_session` for every account's
        stocks of that market with OPEN positions or orders due by the close. A stock whose
        final bar was processed is already settled, so this only reaches the others."""
        delay = _delay(p.latest, now_utc)
        for ccy in pending:
            close = session_close_ts(ccy, day)
            if now_utc < close + delay + MINUTE:
                continue
            for acc in accounts:
                settings = day_settings(s, acc)
                held = set(s.scalars(select(Position.symbol_id).join(
                    Symbol, Symbol.id == Position.symbol_id).where(
                    Position.account_id == acc, Position.status == "OPEN",
                    Symbol.currency == ccy)))
                held |= set(s.scalars(select(DayOrder.symbol_id).join(
                    Symbol, Symbol.id == DayOrder.symbol_id).where(
                    DayOrder.account_id == acc, DayOrder.status == "PENDING",
                    DayOrder.fill_after <= close, Symbol.currency == ccy)))
                for sid in sorted(held):
                    close_session(s, acc, sid, close_ts=close, last_bar=None, settings=settings)
            p.closed.append(ccy)
            save_progress(s, day, p)
            s.commit()


# --- the live page ------------------------------------------------------------------------


def _money(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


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
        "cash": {c: str(v) for c, v in balances(s, account_id=account_id).items()},
        "sell_at_close": sell_at_close_applies(settings, day),
        "positions": _positions(s, account_id, now_utc),
        "trades": _trades(s, account_id, day),
        "scan": _scan(s, day),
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
            "pnl": None if last is None else str(cash((last - pos.avg_cost) * pos.shares)),
            "opened_at": _iso(pos.opened_at),
        })
    return out


def _trades(s: Session, account_id: int, day: date) -> list[dict]:
    out = []
    for t, sym in s.execute(
            select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
            .join(Symbol, Symbol.id == Position.symbol_id)
            .where(Position.account_id == account_id, Trade.side == "SELL",
                   Trade.fill_date == day)
            .order_by(Trade.filled_at, Trade.id)):
        out.append({
            "id": t.id, "at": _iso(t.filled_at),
            "time": None if t.filled_at is None else _hhmm(t.filled_at),
            "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "shares": qty_str(t.shares), "buy": _money(t.avg_cost), "sell": str(t.price),
            "reason": t.reason, "pnl": _money(t.realized_pnl),
        })
    return out


def _scan(s: Session, day: date) -> list[dict]:
    return [{"market": r.market, "rank": r.rank, "symbol_id": r.symbol_id, "ticker": ticker,
             "gap_pct": r.gap_pct, "rel_volume": r.rel_volume, "source": r.source,
             "reason": r.reason}
            for r, ticker in s.execute(
                select(DayScan, Symbol.ticker).join(Symbol, Symbol.id == DayScan.symbol_id)
                .where(DayScan.date == day).order_by(DayScan.market.desc(), DayScan.rank))]


def _events(s: Session, account_id: int) -> list[dict]:
    """The last 200 events of the account and the loop's own (scan, data), newest first."""
    return [{"id": e.id, "at": _iso(e.ts), "time": _hhmm(e.ts), "kind": e.kind, "text": e.text,
             "symbol_id": e.symbol_id, "strategy_id": e.strategy_id}
            for e in s.scalars(select(DayEvent).where(
                (DayEvent.account_id == account_id) | DayEvent.account_id.is_(None))
                .order_by(DayEvent.id.desc()).limit(EVENTS_SHOWN))]
