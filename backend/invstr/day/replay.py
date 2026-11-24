"""Replay recent days (spec 3.8).

A replay runs a DAY strategy over the last N sessions of its markets against a hidden REPLAY
account, minute by minute through the live loop's own engine (`run_minute`, with each
minute's context built by the live loop's helpers), so it uses the live rules: entries,
exits, account limits, slippage, commission and sell at close.

The days are cut to what the best intraday source keeps of 1-minute prices (replays always
trade 1-minute bars, as the live loop does; a 5-minute strategy resamples them), e.g. Yahoo's
7 days.

A replay runs in two phases. Getting prices fetches everything first and stores it; replaying
then trades from stored prices only (a stock carried overnight outside the day's stocks is
the one exception, fetched when needed). The stocks each day: the strategy's watchlists and
the account's holdings, plus, for a strategy using the scan, the day's stocks in play rebuilt
in two passes from the candidates (watchlists, every stock the live scan ever returned, and
STARTER_LIST): daily prices keep the 3 x top N best by gap % times volume against the 20-day
average, then 1-minute bars are fetched for those only and ranked by opening-range relative
volume -> top N. Daily prices for ranking come from `bars` where a stock has them, else are
fetched in batches (Yahoo first, `replay_daily_sources`) into `day_daily_bars`, never into
`bars`, so no daily-run lock is needed. 1-minute bars are fetched several stocks and up to
a week per request.

Fetched prices are stored, so a later replay over the same days skips straight to
replaying. Network calls happen with nothing uncommitted; before each one during market
hours the replay waits while the live loop's DAY_LOCK is held. Progress is a step text, a
count (step_done of step_total) and an overall %. The owner can stop a replay
(`stop_replay`); it stops at its next check and is marked STOPPED, keeping its prices and the
days already replayed. Each replayed minute commits on its own (so the database's write lock
is never held for a whole day); the day's closes, snapshot and progress commit together. A
failure leaves the minutes already committed and marks the replay FAILED.
"""

from __future__ import annotations

import logging
import time as time_mod
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr.accounts import (
    DaySettings,
    create_account,
    day_settings,
    delete_account,
    get_account,
    set_account_strategies,
    unique_account_name,
    update_account,
)
from invstr.calendar import TORONTO, exchange_open, session_close_ts, session_open_ts
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    IntradaySource,
    MinuteBar,
    fetch_minute_days,
    load_minutes,
    store_minutes,
)
from invstr.day.engine import run_minute
from invstr.day.events import log
from invstr.day.live import DAY_LOCK, close_market, minute_context, rel_volume_days, symbol_history
from invstr.day.rules import DayStrategyDef
from invstr.day.scan import (
    MARKET_CURRENCY,
    SCAN_HISTORY_DAYS,
    SOURCE_LABEL,
    _stored_relative_volume,
    definition,
    fetch_days,
    held_symbols,
    previous_sessions,
    stored_days,
    symbol_ref,
    watchlist_symbols,
)
from invstr.day.starter_list import STARTER_LIST
from invstr.models import (
    AccountSnapshot,
    Bar,
    DayDailyBar,
    DayReplay,
    DayScan,
    Order,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Symbol,
    Trade,
)
from invstr.money import cash, qty_str
from invstr.paper.cash import deposit
from invstr.paper.metrics import TWO, cumulative_returns, max_drawdown, pct, trade_stats
from invstr.paper.valuation import fx_on_or_before, snapshot
from invstr.strategies import get_strategy

logger = logging.getLogger(__name__)

DEFAULT_DAYS, MAX_DAYS = 20, 60
DAILY_BATCH = 100  # stocks per daily-price request (one Yahoo batch download)
MINUTE_BATCH = 10  # stocks per 1-minute batch (one IBKR connection)
STOP_CHECK_MINUTES = 30  # replayed minutes between stop checks
# Overall progress % each step fills: daily prices, ranking minutes, minutes, replaying.
DAILY_SPAN, RANK_SPAN, MINUTE_SPAN, REPLAY_SPAN = (0, 10), (10, 45), (45, 70), (70, 100)
STOPPED_BEFORE = "Stopped before it started"
KEPT = "prices fetched so far are kept"
START_CASH = (("CAD", Decimal(25000)), ("USD", Decimal(25000)))
POLL = 1  # seconds between lock checks
PASS_ONE_FACTOR = 3
VOLUME_DAYS = 20
DAILY_LOOKBACK = timedelta(days=45)  # calendar days of daily bars before a replay (>= 20 sessions)
BUSY = ("QUEUED", "RUNNING")
ALREADY_RUNNING = "a replay is already running"
INTERRUPTED = "interrupted by a restart"
SCAN_DELAY = timedelta(minutes=5)
YAHOO_SOME = "Prices from Yahoo for some or all stocks (IBKR didn't have them)"
YAHOO_ALL = "Prices from Yahoo"
_COPIED_ACCOUNT_FIELDS = ("risk_pct", "concentration_pct", "stop_pct", "commission_per_trade",
                          "fx_fee_kind", "fx_fee_value")

DailyRow = tuple[date, float, float, int]  # (date, open, close, volume)


_STEPS: dict[int, tuple[str, int, tuple[int, int], str]] = {}  # replay id -> current step


class ReplayError(Exception):
    """A replay can't go on; the text is shown as the replay's message."""


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _currencies(defn: DayStrategyDef) -> list[str]:
    return [MARKET_CURRENCY[m] for m in defn.markets]


def _sessions_before(currencies: list[str], today: date, n: int) -> list[date]:
    """The last `n` days before `today` on which any of the markets has a session, oldest
    first."""
    days: set[date] = set()
    for ccy in currencies:
        days |= set(previous_sessions(ccy, today, n))
    return sorted(days)[-n:] if n else []


def _sessions_between(currencies: list[str], start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if any(exchange_open(c, d) for c in currencies):
            out.append(d)
        d += timedelta(days=1)
    return out


def _cut(sources: list[IntradaySource], days: int) -> tuple[int, str]:
    """(days that can be replayed, the note when cut) by the best source's 1-minute history."""
    if not sources:
        return days, ""
    best = max(sources, key=lambda src: src.max_history_days(1))
    held = best.max_history_days(1)
    if held >= days:
        return days, ""
    label = SOURCE_LABEL.get(best.name, best.name)
    return held, f"{label} keeps {held} days of 1-minute prices; replayed {held} of {days} days"


def replay_days(strategy: Strategy, today: date, sources: list[IntradaySource],
                days: int = DEFAULT_DAYS) -> list[date]:
    """The last `days` sessions of the strategy's markets before `today`, oldest first, cut
    to what the best source keeps of 1-minute prices."""
    n, _ = _cut(sources, days)
    return _sessions_before(_currencies(definition(strategy)), today, n)


def _busy(s: Session) -> bool:
    return s.scalar(select(DayReplay.id).where(DayReplay.status.in_(BUSY)).limit(1)) is not None


def start_replay(s: Session, strategy_id: int, *, days: int = DEFAULT_DAYS,
                 account_id: int | None = None, created_by: str | None = None,
                 reason: str | None = None, today: date,
                 sources: list[IntradaySource] | None = None) -> DayReplay:
    """Queue a replay of a DAY strategy over the last `days` sessions before `today` (cut to
    what `sources` keep, noted in source_note). Creates its REPLAY account: C$25,000 and
    US$25,000 deposited the day before the first day, the day test defaults or `account_id`'s
    day-trading settings, only this strategy, auto trading on. Flushes."""
    st = get_strategy(s, strategy_id)
    if st.kind != "DAY":
        raise ValueError("only day-trading strategies can be replayed")
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_DAYS}")
    if _busy(s):
        raise ValueError(ALREADY_RUNNING)
    settings, fields = None, {}
    if account_id is not None:
        src = get_account(s, account_id)
        if src.kind != "DAY":
            raise ValueError("settings can only be copied from a day-trading account")
        ds = day_settings(s, account_id)
        settings = {k: getattr(ds, k) for k in DaySettings.__dataclass_fields__
                    if k != "sell_at_close_from"}
        fields = {k: getattr(src, k) for k in _COPIED_ACCOUNT_FIELDS}
    n, note = _cut(sources or [], days)
    sessions = _sessions_before(_currencies(definition(st)), today, n)
    start, end = sessions[0], sessions[-1]
    on = start - timedelta(days=1)
    name = unique_account_name(s, f"Replay: {st.name} {start.isoformat()}–{end.isoformat()}")
    acc = create_account(s, name, kind="REPLAY", day_settings=settings)
    for ccy, amount in START_CASH:
        deposit(s, amount, on, "Replay starting cash", account_id=acc.id, currency=ccy)
    update_account(s, acc.id, auto_trade=True, **fields)
    set_account_strategies(s, acc.id, [st.id])
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=days, start=start, end=end,
                    status="QUEUED", progress=0, message="Waiting to start", source_note=note,
                    created_by=created_by, reason=reason)
    s.add(rep)
    s.flush()
    return rep


def fail_interrupted(s: Session) -> int:
    """At app start: replays left QUEUED or RUNNING by a restart become FAILED. Flushes;
    returns how many."""
    reps = list(s.scalars(select(DayReplay).where(DayReplay.status.in_(BUSY))))
    for rep in reps:
        rep.status, rep.message, rep.finished_at = "FAILED", INTERRUPTED, _utcnow()
    s.flush()
    return len(reps)


def delete_replay(s: Session, replay_id: int) -> None:
    """Delete a replay and its REPLAY account's ledger. Flushes."""
    rep = _replay(s, replay_id)
    if rep.status in BUSY:
        raise ValueError("a running replay can't be deleted")
    sig_ids = select(Signal.id).where(Signal.replay_id == rep.id)
    s.execute(delete(SignalAction).where(SignalAction.signal_id.in_(sig_ids)))
    s.execute(update(Order).where(Order.signal_id.in_(sig_ids)).values(signal_id=None))
    s.execute(delete(Signal).where(Signal.replay_id == rep.id))  # they reference the replay
    delete_account(s, rep.account_id)


def _replay(s: Session, replay_id: int) -> DayReplay:
    rep = s.get(DayReplay, replay_id)
    if rep is None:
        raise LookupError(f"replay {replay_id} not found")
    return rep


# --- the two-pass universe ----------------------------------------------------------------


def pass_one(daily: dict[int, list[DailyRow]], day: date, keep: int) -> list[int]:
    """Symbol ids gapping up on volume on `day`, best first: gap % (open against the
    previous close) times volume against the average of the previous 20 days, both above 0;
    ties by symbol id. `daily` rows are oldest first."""
    scored = []
    for sid, rows in daily.items():
        before = [r for r in rows if r[0] < day]
        today = next((r for r in rows if r[0] == day), None)
        if today is None or not before:
            continue
        prev_close = before[-1][2]
        volumes = [r[3] for r in before[-VOLUME_DAYS:]]
        avg = sum(volumes) / len(volumes)
        if prev_close <= 0 or avg <= 0:
            continue
        gap = (today[1] - prev_close) / prev_close * 100
        ratio = today[3] / avg
        if gap > 0 and ratio > 0:
            scored.append((-round(gap * ratio, 6), sid))
    return [sid for _, sid in sorted(scored)[:keep]]


@dataclass
class _Run:
    replay_id: int
    account_id: int
    strategy: Strategy
    defn: DayStrategyDef
    sources: list[IntradaySource]
    daily_sources: list
    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
    picks: dict[date, list[int]] = field(default_factory=dict)  # stocks in play per day
    days_done: int = 0
    used: set[str] = field(default_factory=set)  # sources of the bars traded on
    tried: set[tuple[int, date]] = field(default_factory=set)  # (stock, day) fetched or tried


def _market_hours(now: datetime) -> bool:
    now_utc = now.astimezone(UTC).replace(tzinfo=None)
    day = now.astimezone(TORONTO).date()
    return any(exchange_open(c, day) and session_open_ts(c, day) <= now_utc
               < session_close_ts(c, day) for c in ("USD", "CAD"))


def _give_way(ctx: _Run) -> None:
    """During market hours, wait while the live loop holds DAY_LOCK (never taken here)."""
    if not _market_hours(ctx.clock()):
        return
    while DAY_LOCK.locked():
        ctx.sleep(POLL)


def _ensure_minutes(s: Session, ctx: _Run, sym: Symbol, days: list[date]) -> None:
    """Fetch and store the days' 1-minute bars the stock lacks (each tried once a replay);
    committed per day, so nothing is pending during the next request. Used while replaying
    for a held stock outside the prepared stocks (carried overnight)."""
    have = stored_days(s, sym.id, days)
    for d in days:
        if d in have or (sym.id, d) in ctx.tried:
            continue
        ctx.tried.add((sym.id, d))
        _give_way(ctx)
        for bars, src in fetch_days(ctx.sources, symbol_ref(sym), [d]):
            store_minutes(s, sym.id, bars, src)
        s.commit()


def _candidates(s: Session, ctx: _Run) -> list[Symbol]:
    """Watchlist stocks, every stock the live scan returned and the starter list, in the
    strategy's markets; starter symbols are created here. Commits."""
    ccys = set(_currencies(ctx.defn))
    ids = watchlist_symbols(s, ctx.strategy)
    ids |= set(s.scalars(select(DayScan.symbol_id).join(Symbol, Symbol.id == DayScan.symbol_id)
                         .where(Symbol.currency.in_(ccys))))
    for ticker, ccy, exchange in STARTER_LIST:
        if ccy not in ccys:
            continue
        sym = s.scalar(select(Symbol).where(Symbol.ticker == ticker, Symbol.currency == ccy))
        if sym is None:
            sym = Symbol(ticker=ticker, currency=ccy, exchange=exchange, name="")
            s.add(sym)
            s.flush()
        ids.add(sym.id)
    s.commit()
    return list(s.scalars(select(Symbol).where(Symbol.id.in_(ids)).order_by(Symbol.id)))


def _load_daily(s: Session, ids: list[int], start: date, end: date) -> dict[int, list[DailyRow]]:
    """Daily rows from `bars` (the investing history) and `day_daily_bars` (fetched by
    replays), `bars` first on the same date; oldest first."""
    out: dict[int, dict[date, DailyRow]] = defaultdict(dict)
    for sid, d, o, c, v in s.execute(
            select(DayDailyBar.symbol_id, DayDailyBar.date, DayDailyBar.open, DayDailyBar.close,
                   DayDailyBar.volume)
            .where(DayDailyBar.symbol_id.in_(ids), DayDailyBar.date >= start,
                   DayDailyBar.date <= end)):
        out[sid][d] = (d, o, c, v)
    for sid, d, o, c, v in s.execute(
            select(Bar.symbol_id, Bar.date, Bar.open, Bar.close, Bar.volume)
            .where(Bar.symbol_id.in_(ids), Bar.date >= start, Bar.date <= end)):
        out[sid][d] = (d, o, c, v)
    return {sid: [rows[d] for d in sorted(rows)] for sid, rows in out.items()}


def _daily_covered(rows: list[DailyRow] | None, start: date, last: date | None) -> bool:
    """Enough daily rows to rank on: the market's last replayed session and VOLUME_DAYS
    sessions before the first day."""
    if last is None:
        return True
    if not rows:
        return False
    return rows[-1][0] >= last and sum(1 for r in rows if r[0] < start) >= VOLUME_DAYS


def fetch_daily(sources: list, refs: list[SymbolRef], start: date, end: date
                ) -> dict[SymbolRef, tuple[list[DailyRow], str]]:
    """Daily (date, open, close, volume) per stock, with the source's name, from the first
    source that has it: a source with `fetch_daily_many` serves the batch at once, others
    stock by stock (`fetch_bars`). Stocks no source has are left out."""
    out: dict[SymbolRef, tuple[list[DailyRow], str]] = {}
    for src in sources:
        todo = [r for r in refs if r not in out]
        if not todo:
            break
        many = getattr(src, "fetch_daily_many", None)
        if many is not None:
            try:
                out.update({r: (rows, src.name) for r, rows in many(todo, start, end).items()
                            if rows})
            except SourceUnavailable:
                continue
            continue
        for ref in todo:
            try:
                bars = src.fetch_bars(ref, start, end)
            except SourceUnavailable:
                continue
            rows = [(b.date, b.open, b.close, b.volume) for b in bars]
            if rows:
                out[ref] = (rows, src.name)
    return out


def _daily_prices(s: Session, ctx: _Run, rep: DayReplay, syms: list[Symbol],
                  days: list[date]) -> None:
    """Daily prices for ranking the candidates, fetched for the stocks without enough of
    them, DAILY_BATCH stocks per request, stored in `day_daily_bars`; commits per batch."""
    start, lookback = days[0], days[0] - DAILY_LOOKBACK
    have = _load_daily(s, [x.id for x in syms], lookback, days[-1])
    last = {c: next((d for d in reversed(days) if exchange_open(c, d)), None)
            for c in {x.currency for x in syms}}
    need = [x for x in syms if not _daily_covered(have.get(x.id), start, last[x.currency])]
    _begin(s, rep, "Getting prices: daily prices to rank stocks in play", len(need), DAILY_SPAN,
           "stocks")
    for i in range(0, len(need), DAILY_BATCH):
        _check_stop(s, rep.id)
        chunk = need[i:i + DAILY_BATCH]
        _give_way(ctx)
        refs = {symbol_ref(x): x for x in chunk}
        got = fetch_daily(ctx.daily_sources, list(refs), lookback, days[-1])
        for ref, (rows, name) in got.items():
            sid = refs[ref].id
            for d, o, c, v in rows:
                s.merge(DayDailyBar(symbol_id=sid, date=d, open=o, close=c, volume=int(v),
                                    source=name))
        s.commit()
        _advance(s, rep, i + len(chunk))


def _fetch_minutes(s: Session, ctx: _Run, rep: DayReplay, wants: dict[int, set[date]],
                   text: str, span: tuple[int, int]) -> None:
    """Fetch and store the 1-minute bars of `wants` (stock -> days) not stored yet, each
    (stock, day) tried once a replay; MINUTE_BATCH stocks per batch (one IBKR connection,
    a week per request), committed per batch, with progress counted in stock-days."""
    todo: dict[int, list[date]] = {}
    for sid, days in sorted(wants.items()):
        days_left = sorted(d for d in days if (sid, d) not in ctx.tried)
        have = stored_days(s, sid, days_left)
        rest = [d for d in days_left if d not in have]
        if rest:
            todo[sid] = rest
    _begin(s, rep, text, sum(len(v) for v in todo.values()), span, "stock-days")
    items = list(todo.items())
    done = 0
    for i in range(0, len(items), MINUTE_BATCH):
        _check_stop(s, rep.id)
        batch = items[i:i + MINUTE_BATCH]
        _give_way(ctx)
        refs = {symbol_ref(s.get(Symbol, sid)): sid for sid, _ in batch}
        got = fetch_minute_days(ctx.sources, {ref: todo[sid] for ref, sid in refs.items()})
        for ref, sid in refs.items():
            ctx.tried |= {(sid, d) for d in todo[sid]}
            for bars, src in got.get(ref, {}).values():
                store_minutes(s, sid, bars, src)
        s.commit()
        done += sum(len(days) for _, days in batch)
        _advance(s, rep, done)


def _kept(ctx: _Run, day: date, daily: dict[int, list[DailyRow]],
          syms: dict[int, Symbol]) -> list[int]:
    """Pass 1 of the day's stocks in play: 3 x top N by gap % times volume (daily bars)."""
    open_ccys = {c for c in _currencies(ctx.defn) if exchange_open(c, day)}
    rows = {sid: r for sid, r in daily.items() if syms[sid].currency in open_ccys}
    return pass_one(rows, day, keep=PASS_ONE_FACTOR * ctx.defn.top_n)


def _rank(s: Session, ctx: _Run, day: date, kept: list[int], syms: dict[int, Symbol]
          ) -> list[int]:
    """Pass 2, from stored 1-minute bars: ranked per market by opening-range relative volume
    (stocks without one after the others, in pass-1 order); markets merged by rank, the
    strategy's first market first on equal ranks, as the live scan's picks are -> top N.
    Stocks without bars that day drop."""
    merged = []
    for m_index, market in enumerate(ctx.defn.markets):
        ccy = MARKET_CURRENCY[market]
        ranked = []
        for order, sid in enumerate(k for k in kept if syms[k].currency == ccy):
            if not stored_days(s, sid, [day]):
                continue
            rel = _stored_relative_volume(s, sid, ccy, day, session_close_ts(ccy, day))
            ranked.append((rel is None, -(rel or 0.0), order, sid))
        ranked.sort()
        merged += [(rank, m_index, sid) for rank, (*_, sid) in enumerate(ranked, start=1)]
    return [sid for *_, sid in sorted(merged)][:ctx.defn.top_n]


# --- running ------------------------------------------------------------------------------


class _Stopped(Exception):
    """The owner asked the replay to stop."""


def _check_stop(s: Session, replay_id: int) -> None:
    if s.scalar(select(DayReplay.stop_requested).where(DayReplay.id == replay_id)):
        raise _Stopped


def _begin(s: Session, rep: DayReplay, text: str, total: int, span: tuple[int, int],
           unit: str) -> None:
    """Start a step: its text, count (0 of `total` `unit`) and the overall % range it fills."""
    rep.step_started_at = _utcnow()
    _STEPS[rep.id] = (text, total, span, unit)
    _advance(s, rep, 0)


def _advance(s: Session, rep: DayReplay, done: int) -> None:
    text, total, (lo, hi), unit = _STEPS[rep.id]
    rep.step_done, rep.step_total = done, total
    rep.progress = lo + (hi - lo) * done // total if total else hi
    rep.message = f"{text} ({done} of {total} {unit})" if total else text
    s.commit()


def _snapshot(s: Session, account_id: int, day: date) -> None:
    fx = fx_on_or_before(s, day)
    if fx is None:
        raise ReplayError(f"no USD/CAD rate on or before {day.isoformat()}")
    snapshot(s, day, fx, account_id=account_id)


def _trade_day(s: Session, ctx: _Run, day: date, universe: set[int],
               picks: list[int]) -> None:
    """The day minute by minute through `run_minute`, the markets' closes, then the day's
    snapshot. Commits after every minute (and after the day's notes), so the live loop,
    owner orders, imports and Claude's writes get in between; the closes and the snapshot
    are only flushed (they commit with the day's progress)."""
    st = ctx.strategy
    open_ccys = [c for c in _currencies(ctx.defn) if exchange_open(c, day)]
    watch = sorted(universe | held_symbols(s, ctx.account_id))
    syms = {sid: sym for sid in watch
            if (sym := s.get(Symbol, sid)).currency in open_ccys}
    days = rel_volume_days([st])
    frames, history, prev_close, close_ts = {}, {}, {}, {}
    for sid, sym in syms.items():
        close = session_close_ts(sym.currency, day)
        frames[sid] = load_minutes(s, sid, session_open_ts(sym.currency, day), close)
        history[sid], prev_close[sid] = symbol_history(s, day, sym, days)
        close_ts[sid] = close
        ctx.used |= set(frames[sid]["source"])
    for sid, sym in syms.items():
        if frames[sid].empty:
            log(s, at=session_open_ts(sym.currency, day), kind="INFO",
                account_id=ctx.account_id, symbol_id=sid,
                text=f"No prices for {sym.ticker} on {day.isoformat()} from any source; "
                     f"it is left out of this day")
    s.commit()
    # The live scan's picks exist from 5 minutes after the open (the scan's due time).
    scan_from = min(session_open_ts(c, day) for c in open_ccys) + SCAN_DELAY
    scan = {st.id: picks} if ctx.defn.use_scan else {}
    lists = {st.id: watchlist_symbols(s, st)}
    by_minute: dict[datetime, dict[int, MinuteBar]] = defaultdict(dict)
    for sid, df in frames.items():
        for ts, o, h, lo, c, v in zip(df.index, df["open"], df["high"], df["low"],
                                      df["close"], df["volume"], strict=True):
            minute = ts.to_pydatetime()
            by_minute[minute][sid] = MinuteBar(minute, o, h, lo, c, int(v))
    for k, minute in enumerate(sorted(by_minute)):
        if k and k % STOP_CHECK_MINUTES == 0:
            _check_stop(s, ctx.replay_id)
        bars = by_minute[minute]
        context = minute_context(minute, bars, frames, history, prev_close,
                                 scan=scan if minute >= scan_from else {},
                                 watchlists=lists, close_ts=close_ts, symbols=syms)
        run_minute(s, ctx.account_id, minute=minute, bars=bars, watch=watch, context=context)
        s.commit()
    for ccy in open_ccys:
        close_market(s, ctx.account_id, ccy, session_close_ts(ccy, day))
    _snapshot(s, ctx.account_id, day)


def _prepare(s: Session, ctx: _Run, rep: DayReplay, days: list[date]) -> dict[date, set[int]]:
    """Phase 1, getting prices: daily prices for ranking, 1-minute prices for the pass-1
    stocks of every day, the picks, then 1-minute prices for every day's stocks (watchlists
    and picks, with the previous sessions their rules look at). Returns each day's stocks
    (the universe); the picks are kept on ctx."""
    ccys = _currencies(ctx.defn)
    lists = watchlist_symbols(s, ctx.strategy)
    if ctx.defn.use_scan:
        candidates = _candidates(s, ctx)
        _daily_prices(s, ctx, rep, candidates, days)
        syms = {x.id: x for x in candidates}
        daily = _load_daily(s, list(syms), days[0] - DAILY_LOOKBACK, days[-1])
        kept = {day: _kept(ctx, day, daily, syms) for day in days}
        wants: dict[int, set[date]] = defaultdict(set)
        for day, sids in kept.items():
            for sid in sids:
                ccy = syms[sid].currency
                wants[sid] |= {day, *previous_sessions(ccy, day, SCAN_HISTORY_DAYS)}
        _fetch_minutes(s, ctx, rep, wants,
                       "Getting prices: 1-minute prices to rank stocks in play", RANK_SPAN)
        ctx.picks = {day: _rank(s, ctx, day, kept[day], syms) for day in days}
    hist_days = rel_volume_days([ctx.strategy])
    universe = {day: lists | set(ctx.picks.get(day, [])) for day in days}
    wants = defaultdict(set)
    for day, sids in universe.items():
        for sid in sids:
            ccy = s.get(Symbol, sid).currency
            if ccy in ccys and exchange_open(ccy, day):
                wants[sid] |= {day, *previous_sessions(ccy, day, hist_days)}
    _fetch_minutes(s, ctx, rep, wants, "Getting prices: 1-minute prices", MINUTE_SPAN)
    return universe


def _run(s: Session, ctx: _Run, rep: DayReplay) -> None:
    ccys = _currencies(ctx.defn)
    days = _sessions_between(ccys, rep.start, rep.end)
    n = len(days)
    if s.get(AccountSnapshot, (ctx.account_id, rep.start - timedelta(days=1))) is None:
        _snapshot(s, ctx.account_id, rep.start - timedelta(days=1))  # the starting value
        s.commit()
    universe = _prepare(s, ctx, rep, days)
    hist_days = rel_volume_days([ctx.strategy])
    _begin(s, rep, "Replaying", n, REPLAY_SPAN, "days")
    for i, day in enumerate(days, start=1):
        _check_stop(s, rep.id)
        for sid in sorted(held_symbols(s, ctx.account_id) - universe[day]):
            sym = s.get(Symbol, sid)  # carried overnight: its prices weren't prepared
            if sym.currency in ccys and exchange_open(sym.currency, day):
                _ensure_minutes(s, ctx, sym, [day, *previous_sessions(sym.currency, day,
                                                                      hist_days)])
        _trade_day(s, ctx, day, universe[day], ctx.picks.get(day, []))
        s.commit()
        ctx.days_done = i
        _advance(s, rep, i)
    if "yahoo" in ctx.used and "Yahoo" not in rep.source_note:
        extra = YAHOO_SOME if any(src.name == "ibkr" for src in ctx.sources) else YAHOO_ALL
        rep.source_note = "; ".join(x for x in (rep.source_note, extra) if x)
    rep.status, rep.progress, rep.finished_at = "DONE", 100, _utcnow()
    rep.message = f"Replayed {n} days"
    s.commit()


def run_replay(session_factory: Callable[[], Session], replay_id: int,
               sources: list[IntradaySource], *, daily_sources: list | tuple = (),
               clock: Callable[[], datetime] | None = None,
               sleep: Callable[[float], None] = time_mod.sleep) -> None:
    """Run a QUEUED replay to the end (DONE), STOPPED when the owner asks, or FAILED with
    the error's text. `sources` are the replay's intraday sources (`replay_sources`),
    `daily_sources` the replay's daily price sources for ranking stocks in play
    (`replay_daily_sources`); `clock` returns an aware now (market hours), `sleep` waits
    between lock checks."""
    clock = clock or (lambda: datetime.now(UTC))
    with session_factory() as s:
        rep = s.get(DayReplay, replay_id)
        if rep is None or rep.status != "QUEUED":
            return
        if rep.stop_requested:
            rep.status, rep.finished_at, rep.message = "STOPPED", _utcnow(), STOPPED_BEFORE
            s.commit()
            return
        rep.status, rep.started_at, rep.message = "RUNNING", _utcnow(), "Starting"
        s.commit()
        ctx: _Run | None = None
        try:
            st = s.get(Strategy, rep.strategy_id)
            ctx = _Run(replay_id, rep.account_id, st, definition(st), list(sources),
                       list(daily_sources), clock, sleep)
            _run(s, ctx, rep)
        except _Stopped:
            s.rollback()
            rep = s.get(DayReplay, replay_id)
            done = ctx.days_done if ctx else 0
            rep.status, rep.finished_at = "STOPPED", _utcnow()
            rep.message = (f"Stopped after {done} replayed days; {KEPT}" if done
                           else f"Stopped while getting prices; {KEPT}")
            s.commit()
        except Exception as e:
            logger.exception("replay %s failed", replay_id)
            s.rollback()
            rep = s.get(DayReplay, replay_id)
            rep.status, rep.finished_at = "FAILED", _utcnow()
            rep.message = str(e) or type(e).__name__
            s.commit()
        finally:
            _STEPS.pop(replay_id, None)


def stop_replay(s: Session, replay_id: int) -> DayReplay:
    """Ask a queued or running replay to stop; it stops at its next check (between price
    batches, days, or every 30 replayed minutes). Flushes."""
    rep = _replay(s, replay_id)
    if rep.status not in BUSY:
        raise ValueError("the replay isn't running")
    rep.stop_requested = True
    s.flush()
    return rep


# --- results ------------------------------------------------------------------------------


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def _trades(s: Session, account_id: int, day: date | None = None) -> list[tuple[Trade, Symbol]]:
    q = (select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
         .join(Symbol, Symbol.id == Position.symbol_id)
         .where(Position.account_id == account_id))
    if day is not None:
        q = q.where(Trade.fill_date == day)
    return list(s.execute(q.order_by(Trade.filled_at, Trade.id)).all())


def replay_result(s: Session, replay_id: int) -> dict:
    """A replay's status and results: return % (first snapshot to last), largest drop, win
    rate, average win/loss %, trades (buys) per replayed day, and per day its buys and P&L
    (CAD, the change in value). Decimals as strings."""
    rep = _replay(s, replay_id)
    st = s.get(Strategy, rep.strategy_id)
    snaps = list(s.scalars(select(AccountSnapshot).where(
        AccountSnapshot.account_id == rep.account_id).order_by(AccountSnapshot.date)))
    series = cumulative_returns([(x.date, x.total_cad, x.net_deposits_cad) for x in snaps])
    trades = _trades(s, rep.account_id)
    stats = trade_stats([t for t, _ in trades])
    buys: dict[date, int] = defaultdict(int)
    for t, _ in trades:
        if t.side == "BUY":
            buys[t.fill_date] += 1
    days = []
    for prev, x in pairwise(snaps):
        if x.date < rep.start:
            continue
        pnl = (x.total_cad - prev.total_cad) - (x.net_deposits_cad - prev.net_deposits_cad)
        days.append({"date": x.date.isoformat(), "trades": buys.get(x.date, 0),
                     "pnl_cad": str(cash(pnl))})
    return {
        "id": rep.id, "strategy_id": rep.strategy_id, "strategy": st.name if st else None,
        "account_id": rep.account_id, "days_requested": rep.days,
        "start": rep.start.isoformat(), "end": rep.end.isoformat(), "status": rep.status,
        "progress": rep.progress, "message": rep.message, "source_note": rep.source_note,
        "step_done": rep.step_done, "step_total": rep.step_total,
        "step_started_at": None if rep.step_started_at is None else rep.step_started_at.isoformat(),
        "stop_requested": bool(rep.stop_requested),
        "created_by": rep.created_by, "reason": rep.reason,
        "started_at": None if rep.started_at is None else rep.started_at.isoformat(),
        "finished_at": None if rep.finished_at is None else rep.finished_at.isoformat(),
        "return_pct": str(pct(series[-1][1])) if len(series) > 1 else None,
        "largest_drop_pct": str(max_drawdown(series)) if len(series) > 1 else None,
        "win_rate": _s(stats.win_rate), "avg_win_pct": _s(stats.avg_gain_pct),
        "avg_loss_pct": _s(stats.avg_loss_pct), "closed_trades": stats.closed,
        "trades_per_day": (str((Decimal(sum(buys.values())) / len(days)).quantize(TWO))
                           if days else None),
        "days": days,
    }


def replay_day(s: Session, replay_id: int, day: date) -> list[dict]:
    """The replay's trades on `day`, in fill order (times in Toronto)."""
    rep = _replay(s, replay_id)
    return [{"id": t.id, "at": None if t.filled_at is None else t.filled_at.isoformat(),
             "filled_at": None if t.filled_at is None else t.filled_at.isoformat(),
             "time": None if t.filled_at is None else t.filled_at.replace(tzinfo=UTC)
             .astimezone(TORONTO).strftime("%H:%M"),
             "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
             "side": t.side, "shares": qty_str(t.shares), "price": str(t.price),
             "reason": t.reason, "pnl": _s(t.realized_pnl)}
            for t, sym in _trades(s, rep.account_id, day)]
