"""Replay recent days (spec 3.8).

A replay runs a DAY strategy over the last N sessions of its markets against a hidden REPLAY
account, minute by minute through the live loop's own engine (`run_minute`, with each
minute's context built by the live loop's helpers), so it uses the live rules: entries,
exits, account limits, slippage, commission and sell at close.

The days are cut to what the best intraday source keeps of 1-minute prices (replays always
trade 1-minute bars, as the live loop does; a 5-minute strategy resamples them), e.g. Yahoo's
7 days. The stocks each day: the strategy's watchlists and the account's holdings, plus, for
a strategy using the scan, the day's stocks in play rebuilt in two passes from the
candidates (watchlists, every stock the live scan ever returned, and STARTER_LIST): daily
bars keep the 3 x top N best by gap % times volume against the 20-day average, then 1-minute
bars are fetched for those only and ranked by opening-range relative volume -> top N.

Fetched bars are stored, so a later replay over the same days is quick. Network calls happen
with nothing uncommitted; before each one during market hours the replay waits while the live
loop's DAY_LOCK is held. Daily bars come through `backfill_bars`/`ensure_bars` under RUN_LOCK
(waited for, up to 10 minutes). Each replayed minute commits on its own (so the database's
write lock is never held for a whole day); the day's closes, snapshot and progress commit
together. A failure leaves the minutes already committed and marks the replay FAILED.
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

from sqlalchemy import func, select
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
from invstr.data.store import ensure_bars
from invstr.day.data import IntradaySource, MinuteBar, load_minutes, store_minutes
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
from invstr.engine.daily_run import RUN_LOCK, backfill_bars
from invstr.models import (
    AccountSnapshot,
    Bar,
    DayReplay,
    DayScan,
    Position,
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
START_CASH = (("CAD", Decimal(25000)), ("USD", Decimal(25000)))
POLL = 1  # seconds between lock checks
RUN_LOCK_WAIT = 600  # seconds the daily bars wait for a daily run before giving up
BACKFILL_CHUNK = 20  # symbols fetched per hold of RUN_LOCK, so a daily run can get in
PASS_ONE_FACTOR = 3
VOLUME_DAYS = 20
DAILY_LOOKBACK = timedelta(days=45)  # calendar days of daily bars before a replay (>= 20 sessions)
BUSY = ("QUEUED", "RUNNING")
ALREADY_RUNNING = "a replay is already running"
INTERRUPTED = "interrupted by a restart"
RUN_BUSY = "daily run busy"
SCAN_DELAY = timedelta(minutes=5)
YAHOO_SOME = "Prices from Yahoo for some or all stocks (IBKR didn't have them)"
YAHOO_ALL = "Prices from Yahoo"
_COPIED_ACCOUNT_FIELDS = ("risk_pct", "concentration_pct", "stop_pct", "commission_per_trade",
                          "fx_fee_kind", "fx_fee_value")

DailyRow = tuple[date, float, float, int]  # (date, open, close, volume)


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
    bar_sources: list
    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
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
    committed per day, so nothing is pending during the next request."""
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


def _take_run_lock(ctx: _Run) -> None:
    waited = 0
    while not RUN_LOCK.acquire():
        if waited >= RUN_LOCK_WAIT:
            raise ReplayError(RUN_BUSY)
        ctx.sleep(POLL)
        waited += POLL


def _daily_bars(s: Session, ctx: _Run, syms: list[Symbol], through: date) -> None:
    """Daily bars through `through`: fetched for stocks with none (`backfill_bars`), brought
    up to date for stale ones nobody holds (the daily run keeps held stocks current), under
    RUN_LOCK a chunk at a time, committed per stock so no write waits on the network."""
    last = dict(s.execute(select(Bar.symbol_id, func.max(Bar.date))
                          .where(Bar.symbol_id.in_([x.id for x in syms]))
                          .group_by(Bar.symbol_id)).all())
    held = set(s.scalars(select(Position.symbol_id).where(Position.status == "OPEN")))
    need = [x for x in syms if x.id not in last or (last[x.id] < through and x.id not in held)]
    for i in range(0, len(need), BACKFILL_CHUNK):
        chunk = need[i:i + BACKFILL_CHUNK]
        _take_run_lock(ctx)
        try:
            for x in chunk:
                _give_way(ctx)
                if x.id in last:
                    ensure_bars(s, x, through, ctx.bar_sources)
                else:
                    backfill_bars(s, [x], through, ctx.bar_sources)
                s.commit()
        finally:
            RUN_LOCK.release()


def _load_daily(s: Session, ids: list[int], start: date, end: date) -> dict[int, list[DailyRow]]:
    out: dict[int, list[DailyRow]] = defaultdict(list)
    for sid, d, o, c, v in s.execute(
            select(Bar.symbol_id, Bar.date, Bar.open, Bar.close, Bar.volume)
            .where(Bar.symbol_id.in_(ids), Bar.date >= start, Bar.date <= end)
            .order_by(Bar.symbol_id, Bar.date)):
        out[sid].append((d, o, c, v))
    return dict(out)


def _picks(s: Session, ctx: _Run, day: date, daily: dict[int, list[DailyRow]],
           syms: dict[int, Symbol]) -> list[int]:
    """The day's stocks in play: pass 1 on daily bars (3 x top N), then 1-minute bars for
    those, ranked per market by opening-range relative volume (stocks without one after the
    others, in pass-1 order); markets merged by rank, the strategy's first market first on
    equal ranks, as the live scan's picks are -> top N. Stocks without bars that day drop."""
    open_ccys = {c for c in _currencies(ctx.defn) if exchange_open(c, day)}
    rows = {sid: r for sid, r in daily.items() if syms[sid].currency in open_ccys}
    kept = pass_one(rows, day, keep=PASS_ONE_FACTOR * ctx.defn.top_n)
    for sid in kept:
        sym = syms[sid]
        _ensure_minutes(s, ctx, sym,
                        [day, *previous_sessions(sym.currency, day, SCAN_HISTORY_DAYS)])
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


def _progress(s: Session, rep: DayReplay, i: int, n: int, what: str) -> None:
    rep.message = f"Day {i} of {n} · {what}"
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
    for minute in sorted(by_minute):
        bars = by_minute[minute]
        context = minute_context(minute, bars, frames, history, prev_close,
                                 scan=scan if minute >= scan_from else {},
                                 watchlists=lists, close_ts=close_ts, symbols=syms)
        run_minute(s, ctx.account_id, minute=minute, bars=bars, watch=watch, context=context)
        s.commit()
    for ccy in open_ccys:
        close_market(s, ctx.account_id, ccy, session_close_ts(ccy, day))
    _snapshot(s, ctx.account_id, day)


def _run(s: Session, ctx: _Run, rep: DayReplay) -> None:
    ccys = _currencies(ctx.defn)
    days = _sessions_between(ccys, rep.start, rep.end)
    n = len(days)
    if s.get(AccountSnapshot, (ctx.account_id, rep.start - timedelta(days=1))) is None:
        _snapshot(s, ctx.account_id, rep.start - timedelta(days=1))  # the starting value
        s.commit()
    daily: dict[int, list[DailyRow]] = {}
    syms: dict[int, Symbol] = {}
    if ctx.defn.use_scan:
        rep.message = "Fetching daily prices"
        s.commit()
        candidates = _candidates(s, ctx)
        _daily_bars(s, ctx, candidates, rep.end)
        syms = {x.id: x for x in candidates}
        daily = _load_daily(s, list(syms), rep.start - DAILY_LOOKBACK, rep.end)
    lists = watchlist_symbols(s, ctx.strategy)
    hist_days = rel_volume_days([ctx.strategy])
    for i, day in enumerate(days, start=1):
        _progress(s, rep, i, n, "fetching prices")
        picks = _picks(s, ctx, day, daily, syms) if ctx.defn.use_scan else []
        universe = lists | set(picks)
        for sid in sorted(universe | held_symbols(s, ctx.account_id)):
            sym = s.get(Symbol, sid)
            if sym.currency in ccys and exchange_open(sym.currency, day):
                _ensure_minutes(s, ctx, sym, [day, *previous_sessions(sym.currency, day,
                                                                      hist_days)])
        _progress(s, rep, i, n, "trading")
        _trade_day(s, ctx, day, universe, picks)
        rep.progress = round(i * 100 / n)
        s.commit()
    if "yahoo" in ctx.used and "Yahoo" not in rep.source_note:
        extra = YAHOO_SOME if any(src.name == "ibkr" for src in ctx.sources) else YAHOO_ALL
        rep.source_note = "; ".join(x for x in (rep.source_note, extra) if x)
    rep.status, rep.progress, rep.finished_at = "DONE", 100, _utcnow()
    rep.message = f"Replayed {n} days"
    s.commit()


def run_replay(session_factory: Callable[[], Session], replay_id: int,
               sources: list[IntradaySource], *, bar_sources: list | tuple = (),
               clock: Callable[[], datetime] | None = None,
               sleep: Callable[[float], None] = time_mod.sleep) -> None:
    """Run a QUEUED replay to the end (DONE) or FAILED with the error's text. `sources` are
    the replay's intraday sources (`replay_sources`), `bar_sources` the daily runs' sources;
    `clock` returns an aware now (market hours), `sleep` waits between lock checks."""
    clock = clock or (lambda: datetime.now(UTC))
    with session_factory() as s:
        rep = s.get(DayReplay, replay_id)
        if rep is None or rep.status != "QUEUED":
            return
        rep.status, rep.started_at, rep.message = "RUNNING", _utcnow(), "Starting"
        s.commit()
        try:
            st = s.get(Strategy, rep.strategy_id)
            ctx = _Run(replay_id, rep.account_id, st, definition(st), list(sources),
                       list(bar_sources), clock, sleep)
            _run(s, ctx, rep)
        except Exception as e:
            logger.exception("replay %s failed", replay_id)
            s.rollback()
            rep = s.get(DayReplay, replay_id)
            rep.status, rep.finished_at = "FAILED", _utcnow()
            rep.message = str(e) or type(e).__name__
            s.commit()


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
