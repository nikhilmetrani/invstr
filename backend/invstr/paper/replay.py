"""Replay an investment strategy over past months (spec 3).

A replay runs an INVESTING strategy, with the rules it had when the replay started
(`DayReplay.definition`), over the run days of the last 1-36 months against a hidden REPLAY
account, through the daily run's own per-account steps: fill pending orders and stops, margin
calls and borrow fees on shorts, the day's signals (replay-scoped, never the live `signals`
rows), automatic trading, snapshot.

Its stocks: a fixed list chosen at the start (its watchlists' stocks, with the broader list
also the S&P 500 + TSX 60), plus with the morning scan each day's picks, rebuilt from daily
prices over the scan's pool (`common.scan_pool`) per market, top N each, the way day
replays rank theirs (pass one; there are no 1-minute prices months back). The scan fetches
its whole pool like the broader list. The buys of a day are limited to the fixed list and
that day's picks; sells never are.

Two phases. Getting prices: full daily history into `bars` for the replay's stocks without
any, and the missing days of stale ones (last bar before their own exchange's last session
on or before the end), both batched (`fetch_history_many`), then USD/CAD rates (only the
missing dates) if any replayed day lacks one. Batch and rate requests happen with nothing
uncommitted; their results are stored under RUN_LOCK (waited for, up to RUN_LOCK_WAIT
seconds), so the daily run never races the replay for the same rows. The exception is a
stale stock whose refetch disagrees with its stored adjusted closes: it goes through
`ensure_bars` under RUN_LOCK, as in the daily run, which fetches with its writes pending
(full history replaced, any clean split applied to positions). Stocks still without a price are left out and
named in `source_note`. Replaying: day by day from stored data only, committed once per day,
with stop checks between days and between price batches.

Results add buy-and-hold: the starting cash in CAD at the first day's rate, spread evenly
across the replay's fixed stocks that have a bar on the first day at that day's close,
valued on the stored close and each day's rate, no fees, no dividends (as the replay itself).
"""

from __future__ import annotations

import copy
import logging
import threading
import time as time_mod
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.accounts import unique_account_name
from invstr.calendar import exchange_open, is_run_day, run_days
from invstr.data.store import (
    HISTORY_DAYS,
    OVERLAP_DAYS,
    FxResult,
    _ref,
    append_bars,
    ensure_bars,
    fetch_history_many,
    get_frame,
    store_history,
)
from invstr.data.types import SourceUnavailable
from invstr.day.replay import DAILY_LOOKBACK, load_daily, market_picks, scan_side
from invstr.day.scan import MARKET_CURRENCY
from invstr.direction import OPENING_SIDES
from invstr.engine.daily_run import RUN_LOCK
from invstr.engine.signals import replay_signals, strategy_series, visible_signals
from invstr.models import AccountSnapshot, Bar, DayReplay, FxRate, Order, Position, Symbol
from invstr.money import D, cash, px
from invstr.paper.autotrade import trade_signals
from invstr.paper.borrow import charge_borrow_fees
from invstr.paper.margin import margin_calls
from invstr.paper.metrics import TWO, max_drawdown, pct
from invstr.paper.orders import cancel_order, fill_orders_for
from invstr.paper.positions import apply_split
from invstr.paper.stops import process_stops
from invstr.paper.valuation import fx_on_or_before, snapshot
from invstr.replays import common
from invstr.replays.common import ALREADY_RUNNING, JobProgress, ReplayError, get_replay, utcnow
from invstr.replays.sides import closes_between, side_lines
from invstr.strategies import get_strategy
from invstr.strategy.rules import StrategyDef

log = logging.getLogger(__name__)

DEFAULT_MONTHS, MAX_MONTHS = 6, 36
MAX_CASH = 10**9  # starting cash per currency, at most
CURRENCIES = ("CAD", "USD")
HISTORY_BATCH = 100  # stocks per history request (one Yahoo batch download)
FX_GAP_DAYS = 5  # a replayed day needs a rate at most this many days old
FX_LOOKBACK = timedelta(days=10)
LOOKBACK = 400  # sessions of history before the first day for the indicators
RUN_LOCK_WAIT = 600  # seconds to wait for the daily run before giving up
RUN_BUSY = "daily run busy"
# Overall progress % each step fills: daily prices, USD/CAD rates, replaying.
HISTORY_SPAN, FX_SPAN, REPLAY_SPAN = (0, 30), (30, 35), (35, 100)
STOCK_IDS = "replay_stock_ids"  # key in DayReplay.definition: the stocks chosen at start
BUY_AND_HOLD = "replay_buy_and_hold"  # key in DayReplay.definition: stored once it finishes
SIDES = "replay_sides"  # key in DayReplay.definition: returns by currency, stored with it
RESERVED = (STOCK_IDS, BUY_AND_HOLD, SIDES)


def _months_before(d: date, months: int) -> date:
    m = d.month - 1 - months
    year, month = d.year + m // 12, m % 12 + 1
    for day in range(d.day, 0, -1):  # 31 March minus one month is 28/29 February
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def replay_period(today: date, months: int) -> tuple[date, date]:
    """(first run day on or after `today` minus `months` calendar months, last run day
    before `today`)."""
    start = _months_before(today, months)
    while not is_run_day(start):
        start += timedelta(days=1)
    end = today - timedelta(days=1)
    while not is_run_day(end):
        end -= timedelta(days=1)
    return start, end


def _definition(rep: DayReplay) -> StrategyDef:
    return StrategyDef.model_validate(
        {k: v for k, v in rep.definition.items() if k not in RESERVED})


def start_invest_replay(s: Session, strategy_id: int, *, months: int = DEFAULT_MONTHS,
                        stocks: str | None = None, cash_cad: Decimal = Decimal(25000),
                        cash_usd: Decimal = Decimal(25000), account_id: int | None = None,
                        created_by: str | None = None, reason: str | None = None,
                        today: date, watchlists_all: bool | None = None,
                        watchlist_ids: list[int] | None = None, scan_on: bool | None = None,
                        scan_markets: list[str] | None = None, scan_top_n: int | None = None,
                        broader: bool | None = None) -> DayReplay:
    """Queue a replay of an INVESTING strategy over the run days of the last `months` months
    before `today`. Its stocks (`common.stock_choice`: the given watchlists_all,
    watchlist_ids, scan_on, scan_markets, scan_top_n and broader over the prefill; the old
    `stocks` is mapped). The fixed list, its watchlists' stocks and with `broader` the
    starter list (missing symbols created now), is kept with a copy of the strategy's rules;
    with the scan on, each day's picks are rebuilt while it runs. Creates its REPLAY account: the starting
    cash deposited the day before the first day, settings from `account_id` (an INVESTING
    account) or a new account's defaults, only this strategy, auto trading on. Flushes."""
    st = get_strategy(s, strategy_id)
    if st.kind != "INVESTING":
        raise ValueError("only investment strategies can be replayed here")
    if not 1 <= months <= MAX_MONTHS:
        raise ValueError(f"months must be between 1 and {MAX_MONTHS}")
    given = {"watchlists_all": watchlists_all, "watchlist_ids": watchlist_ids,
             "scan_on": scan_on, "scan_markets": scan_markets, "scan_top_n": scan_top_n,
             "broader": broader}
    picked = common.stock_choice(s, kind="INVESTING", settings_account_id=account_id,
                                 strategy_markets=["US", "CA"], given=given, stocks=stocks)
    cash_cad, cash_usd = D(cash_cad), D(cash_usd)
    if not (cash_cad.is_finite() and cash_usd.is_finite()) or max(cash_cad, cash_usd) > MAX_CASH:
        raise ValueError(f"starting cash can be at most {MAX_CASH:,} in each currency")
    cash_cad, cash_usd = cash(cash_cad), cash(cash_usd)
    if cash_cad < 0 or cash_usd < 0:
        raise ValueError("starting cash can't be negative")
    if cash_cad == 0 and cash_usd == 0:
        raise ValueError("starting cash must be more than 0")
    if common.busy(s):
        raise ValueError(ALREADY_RUNNING)
    start, end = replay_period(today, months)
    name = unique_account_name(s, f"Replay: {st.name} {start.isoformat()}–{end.isoformat()}")
    acc = common.make_replay_account(
        s, strategy=st, start=start, name=name, cash=(("CAD", cash_cad), ("USD", cash_usd)),
        settings_account_id=account_id, kind="INVESTING")
    rep = DayReplay(strategy_id=st.id, account_id=acc.id, days=len(run_days(start, end)),
                    start=start, end=end, status="QUEUED", progress=0,
                    message="Waiting to start", source_note="", created_by=created_by,
                    reason=reason, kind="INVESTING", months=months, cash_cad=cash_cad,
                    cash_usd=cash_usd)
    common.set_stock_choice(rep, acc, picked)
    ids = common.fixed_stocks(s, rep, set(CURRENCIES))
    rep.definition = {**copy.deepcopy(st.definition), STOCK_IDS: sorted(ids)}
    s.add(rep)
    s.flush()
    return rep


# --- getting prices -----------------------------------------------------------------------


@dataclass
class _Run:
    sources: list
    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
    progress: JobProgress


def _take_run_lock(ctx: _Run) -> None:
    """Wait for the daily run to finish (RUN_LOCK), at most RUN_LOCK_WAIT seconds."""
    waited = 0.0
    while not RUN_LOCK.acquire():
        if waited >= RUN_LOCK_WAIT:
            raise ReplayError(RUN_BUSY)
        ctx.sleep(common.POLL)
        waited += common.POLL


def last_session(currency: str, end: date) -> date:
    """The stock's own exchange's last session on or before `end`."""
    d = end
    while not exchange_open(currency, d):
        d -= timedelta(days=1)
    return d


def _store_batch(s: Session, ctx: _Run, got: dict, refs: dict, store) -> None:
    """Store a fetched batch under one RUN_LOCK; commits."""
    _take_run_lock(ctx)
    try:
        for ref, (bars, src) in got.items():
            store(refs[ref], bars, src)
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        RUN_LOCK.release()


def _bars(s: Session, ctx: _Run, rep: DayReplay, syms: list[Symbol]) -> None:
    """Full history for the stocks without bars and the missing days of stale ones (last
    bar before their exchange's last session on or before the end), both in batches of
    HISTORY_BATCH fetched with nothing uncommitted and stored under one RUN_LOCK per batch.
    A stale stock whose refetch disagrees with stored adjusted closes is refreshed with
    `ensure_bars` instead (with any clean split applied to positions, as the daily run).
    Commits per batch / stock."""
    last = dict(s.execute(select(Bar.symbol_id, func.max(Bar.date))
                          .where(Bar.symbol_id.in_([x.id for x in syms]))
                          .group_by(Bar.symbol_id)).all())
    missing = [x for x in syms if x.id not in last]
    stale = [x for x in syms
             if x.id in last and last[x.id] < last_session(x.currency, rep.end)]
    common.begin(s, rep, f"{common.PRICES_STEP}: daily prices", len(missing) + len(stale),
                 HISTORY_SPAN, "stocks")
    done = 0

    def full(sym: Symbol, bars, src) -> None:
        if s.scalar(select(Bar.date).where(Bar.symbol_id == sym.id).limit(1)) is None:
            store_history(s, sym, bars, src)  # else the daily run got there first

    readjusted: list[Symbol] = []

    def tail(sym: Symbol, bars, src) -> None:
        if append_bars(s, sym, bars, src, rep.end) is None:
            readjusted.append(sym)

    for todo, store in ((missing, full), (stale, tail)):
        for i in range(0, len(todo), HISTORY_BATCH):
            common.check_stop(s, rep.id)
            chunk = todo[i:i + HISTORY_BATCH]
            common.give_way(ctx.clock, ctx.sleep)
            refs = {_ref(x): x for x in chunk}
            since = (rep.end - timedelta(days=HISTORY_DAYS) if store is full
                     else min(last[x.id] for x in chunk) - timedelta(days=OVERLAP_DAYS))
            got = fetch_history_many(ctx.sources, list(refs), since, rep.end)
            _store_batch(s, ctx, got, refs, store)
            done += len(chunk)
            common.advance(s, rep, done)
    for sym in readjusted:  # stored history is stale: ensure_bars replaces it
        common.check_stop(s, rep.id)
        common.give_way(ctx.clock, ctx.sleep)
        _take_run_lock(ctx)
        try:
            r = ensure_bars(s, sym, rep.end, ctx.sources)
            if r.split_ratio is not None:  # as the daily run: bars and positions together
                apply_split(s, sym.id, r.split_ratio, on=rep.end)
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            RUN_LOCK.release()


def _fx_needed(s: Session, days: list[date]) -> bool:
    """Whether the starting snapshot (the day before the first day) or a replayed day lacks
    a rate at most FX_GAP_DAYS old."""
    first = days[0] - timedelta(days=1)
    if fx_on_or_before(s, first) is None:
        return True
    known = sorted(s.scalars(select(FxRate.date).where(
        FxRate.date >= first - timedelta(days=FX_GAP_DAYS), FxRate.date <= days[-1])))
    j, latest = 0, None
    for d in [first, *days]:
        while j < len(known) and known[j] <= d:
            latest = known[j]
            j += 1
        if latest is None or (d - latest).days > FX_GAP_DAYS:
            return True
    return False


def _fx(s: Session, ctx: _Run, rep: DayReplay, days: list[date]) -> None:
    """USD/CAD rates from FX_LOOKBACK before the first day, if any replayed day (or the
    starting snapshot) lacks a recent one; only dates without a stored rate are added.
    Commits."""
    need = _fx_needed(s, days)
    common.begin(s, rep, f"{common.PRICES_STEP}: USD/CAD rates", 1 if need else 0, FX_SPAN,
                 "requests")
    if not need:
        return
    common.check_stop(s, rep.id)
    common.give_way(ctx.clock, ctx.sleep)
    rates, name = {}, None
    for src in ctx.sources:
        try:
            got = src.fetch_usd_cad(rep.start - FX_LOOKBACK, rep.end)
        except SourceUnavailable:
            continue
        rates = {d: r for d, r in got.items() if r and r > 0}
        if rates:
            name = src.name
            break
    if rates:
        _take_run_lock(ctx)
        try:
            stored = set(s.scalars(select(FxRate.date).where(FxRate.date.in_(rates))))
            for d, r in rates.items():
                if d not in stored:  # never overwrite a rate the daily run stored
                    s.add(FxRate(date=d, usd_cad=r, source=name))
            s.commit()
        finally:
            RUN_LOCK.release()
    common.advance(s, rep, 1)


def _prepare(s: Session, ctx: _Run, rep: DayReplay, days: list[date]
             ) -> tuple[list[int], dict[date, set[int]]]:
    """Phase 1. Returns the fixed stocks to replay (those with a bar on or before the last
    day; the others are named in source_note) and, with the scan, each day's picks. The scan
    needs the daily prices of its whole pool (the broader list's fetch), ranked by
    `_scan_picks`."""
    ids = set(rep.definition.get(STOCK_IDS, []))
    pool: set[int] = set()
    if rep.scan_on:
        pool = common.scan_pool(s, rep, {MARKET_CURRENCY[m] for m in rep.scan_markets})
        s.commit()
    syms = list(s.scalars(select(Symbol).where(Symbol.id.in_(ids | pool)).order_by(Symbol.id)))
    _bars(s, ctx, rep, syms)
    _fx(s, ctx, rep, days)
    have = set(s.scalars(select(Bar.symbol_id).where(
        Bar.symbol_id.in_([x.id for x in syms]), Bar.date <= rep.end).distinct()))
    notes = []
    dropped = [x.ticker for x in syms if x.id in ids and x.id not in have]
    if dropped:
        notes.append(f"No prices for {', '.join(dropped)}; left out")
    unranked = len(pool - ids - have)
    if unranked:
        notes.append(f"No prices for {unranked} morning scan "
                     f"{'stock' if unranked == 1 else 'stocks'}; left out of the scan")
    if notes:
        rep.source_note = "; ".join(notes)
        s.commit()
    picks = _scan_picks(s, rep, days, pool & have) if rep.scan_on else {}
    return [x.id for x in syms if x.id in ids and x.id in have], picks


def _scan_picks(s: Session, rep: DayReplay, days: list[date], pool: set[int]
                ) -> dict[date, set[int]]:
    """Each day's morning scan picks, rebuilt from daily prices as day replays rank theirs
    (`market_picks`: gap % at the open times the day's volume against the 20-day average;
    gap downs for a SHORT strategy), the top `scan_top_n` per market open that day. A day's
    picks read prices up to that day only, and are traded from its close (signals at the
    close fill at the next open)."""
    currency = dict(s.execute(select(Symbol.id, Symbol.currency).where(Symbol.id.in_(pool))).all())
    daily = load_daily(s, list(currency), days[0] - DAILY_LOOKBACK, days[-1])
    side = scan_side(_definition(rep).direction)
    return {d: set(market_picks(daily, currency, d, list(rep.scan_markets), rep.scan_top_n,
                                side))
            for d in days}


# --- replaying ----------------------------------------------------------------------------


def _fx_on(s: Session, d: date):
    fx = fx_on_or_before(s, d)
    if fx is None:
        raise ReplayError(f"no USD/CAD rate on or before {d.isoformat()}")
    return fx


def _run(s: Session, ctx: _Run, rep: DayReplay) -> None:
    acc = rep.account_id
    sd = _definition(rep)
    days = run_days(rep.start, rep.end)
    n = len(days)
    kept, picks = _prepare(s, ctx, rep, days)
    before = rep.start - timedelta(days=1)
    if s.get(AccountSnapshot, (acc, before)) is None:
        snapshot(s, before, _fx_on(s, before), account_id=acc)  # the starting value
        s.commit()
    series = {}
    for sid in sorted(set(kept).union(*picks.values())):
        df = get_frame(s, sid, rep.end, lookback=LOOKBACK + n)
        if not df.empty:
            series[sid] = strategy_series(sd, df)
    fixed = set(kept)
    common.begin(s, rep, common.REPLAYING_STEP, n, REPLAY_SPAN, "days")
    for i, d in enumerate(days, start=1):
        common.check_stop(s, rep.id)
        fx = _fx_on(s, d)
        fill_orders_for(s, d, fx, account_id=acc)
        process_stops(s, d, fx, account_id=acc)
        margin_calls(s, d, account_id=acc)  # the notes are the daily run's, not a replay's
        charge_borrow_fees(s, d, account_id=acc)
        allowed = fixed | picks.get(d, set())  # the day's stocks: the fixed list + its picks
        held = set(s.scalars(select(Position.symbol_id).where(
            Position.account_id == acc, Position.status == "OPEN")))
        replay_signals(s, d, replay_id=rep.id, strategy_id=rep.strategy_id, sd=sd,
                       account_id=acc, series={sid: f for sid, f in series.items()
                                               if sid in allowed or sid in held})
        trade_signals(s, d, account_id=acc, allowed=allowed,
                      signals=visible_signals(s, account_id=acc, today=d, replay_id=rep.id))
        snapshot(s, d, fx, account_id=acc)
        ctx.progress.days_done = i
        common.advance(s, rep, i)  # the day's one commit
    pending = list(s.scalars(select(Order.id).where(
        Order.account_id == acc, Order.status == "PENDING").order_by(Order.id)))
    for order_id in pending:
        cancel_order(s, order_id, account_id=acc)
    notes = [f"Replayed {n} days"]
    if len(pending) == 1:
        notes.append("1 order still pending at the end was cancelled")
    elif pending:
        notes.append(f"{len(pending)} orders still pending at the end were cancelled")
    rep.status, rep.progress, rep.finished_at = "DONE", 100, utcnow()
    rep.message = "; ".join(notes)
    store_buy_and_hold(s, rep)
    s.commit()


def run_invest_replay(session_factory: Callable[[], Session], replay_id: int, *,
                      daily_sources: list, clock: Callable[[], datetime] | None = None,
                      sleep: Callable[[float], None] = time_mod.sleep) -> None:
    """Run a QUEUED investment replay to the end (DONE), STOPPED when the owner asks, or
    FAILED with the error's text. `daily_sources` are the replay's daily price sources
    (Yahoo first, IBKR on the replay's client id); `clock` returns an aware now (market
    hours, to give way to the live day-trading loop), `sleep` waits between lock checks."""
    clock = clock or (lambda: datetime.now(UTC))

    def body(s: Session, rep: DayReplay, progress: JobProgress) -> None:
        _run(s, _Run(list(daily_sources), clock, sleep, progress), rep)

    common.run_replay_job(session_factory, replay_id, body, on_stopped=store_buy_and_hold)


# --- results ------------------------------------------------------------------------------


class BuyAndHoldHoldings(NamedTuple):
    """Buy-and-hold's stocks: shares and first-day close per stock id, the USD ones, the
    starting cash in CAD and the first day's rate."""

    shares: dict[int, Decimal]
    first: dict[int, Decimal]
    usd: set[int]
    total: Decimal
    fx0: FxResult


def buy_and_hold_holdings(s: Session, rep: DayReplay) -> BuyAndHoldHoldings | None:
    """Buy-and-hold's shares: the starting cash (CAD at the first day's rate) spread evenly
    across the replay's stocks with a bar on the first day, at that close. None without a
    first-day rate or any such stock."""
    fx0 = fx_on_or_before(s, rep.start)
    ids = (rep.definition or {}).get(STOCK_IDS, [])
    if fx0 is None or not ids:
        return None
    first = {sid: px(D(str(c))) for sid, c in s.execute(
        select(Bar.symbol_id, Bar.close).where(Bar.symbol_id.in_(ids), Bar.date == rep.start))}
    if not first:
        return None
    usd = set(s.scalars(select(Symbol.id).where(Symbol.id.in_(first),
                                                Symbol.currency == "USD")))
    total = (rep.cash_cad or Decimal(0)) + (rep.cash_usd or Decimal(0)) * fx0.rate
    per = total / len(first)
    shares = {sid: per / (c * (fx0.rate if sid in usd else 1)) for sid, c in first.items()}
    return BuyAndHoldHoldings(shares, first, usd, total, fx0)


class BuyAndHoldData(NamedTuple):
    """Buy-and-hold's holdings and their stored closes (date, symbol id, close) from the
    first day through the last, by date: loaded once for the combined line and the sides."""

    held: BuyAndHoldHoldings
    closes: list[tuple[date, int, Decimal]]


def buy_and_hold_data(s: Session, rep: DayReplay, last: date) -> BuyAndHoldData | None:
    held = buy_and_hold_holdings(s, rep)
    if held is None:
        return None
    return BuyAndHoldData(held, closes_between(s, "INVESTING", set(held.first), rep.start, last))


def buy_and_hold(s: Session, rep: DayReplay, dates: list[date], start_cad: Decimal | None,
                 data: BuyAndHoldData | None = None) -> dict:
    """The replay's starting cash (CAD at the first day's rate) spread evenly across its
    stocks with a bar on the first day, at that close; valued on `dates` (CAD, stored close,
    each day's rate; 0 before the first day). No fees, no dividends. With `start_cad` (the
    replay's first value) its dollars on that base, from the unrounded return: each point's
    `value_cad`, `gain_cad` and `end_value_cad`. `data` is reused when the caller loaded it."""
    empty = {"return_pct": None, "largest_drop_pct": None, "gain_cad": None,
             "end_value_cad": None, "series": []}
    if not dates:
        return empty
    data = data or buy_and_hold_data(s, rep, dates[-1])
    if data is None:
        return empty
    shares, first, usd, total, fx0 = data.held
    last = dates[-1]
    closes: dict[date, list[tuple[int, Decimal]]] = defaultdict(list)
    for d, sid, c in data.closes:
        closes[d].append((sid, c))
    rates = dict(s.execute(select(FxRate.date, FxRate.usd_cad).where(
        FxRate.date > fx0.rate_date, FxRate.date <= last)).all())
    price, rate = dict(first), fx0.rate
    series: list[tuple[date, Decimal]] = []  # value over the starting cash
    d, i = rep.start, 0
    while i < len(dates):
        if dates[i] < rep.start:
            series.append((dates[i], Decimal(1)))
            i += 1
            continue
        while d <= dates[i]:  # carry closes and rates forward day by day
            rate = rates.get(d, rate)
            price.update(closes.get(d, ()))
            d += timedelta(days=1)
        value = sum((shares[sid] * price[sid] * (rate if sid in usd else 1)
                     for sid in shares), Decimal(0))
        series.append((dates[i], value / total))
        i += 1
    returns = [(x, (r - 1) * 100) for x, r in series]
    out = {"return_pct": str(pct(returns[-1][1])),
           "largest_drop_pct": str(max_drawdown(returns)),
           "gain_cad": None, "end_value_cad": None,
           "series": [{"date": x.isoformat(), "return_pct": str(pct(r))} for x, r in returns]}
    if start_cad is not None:
        out["gain_cad"] = str(cash(start_cad * series[-1][1] - start_cad))
        out["end_value_cad"] = str(cash(start_cad * series[-1][1]))
        for pt, (_, r) in zip(out["series"], series, strict=True):
            pt["value_cad"] = str(cash(start_cad * r))
    return out


def _finished_results(s: Session, rep: DayReplay, snaps: list[AccountSnapshot]) -> dict:
    """Buy-and-hold and the returns by currency side, loading buy-and-hold's prices once."""
    dates = [d for d, _ in common.value_series(snaps)]
    data = buy_and_hold_data(s, rep, dates[-1]) if dates else None
    start_cad = snaps[0].total_cad if snaps else None
    return {BUY_AND_HOLD: buy_and_hold(s, rep, dates, start_cad, data),
            SIDES: side_lines(s, rep, data)}


def store_buy_and_hold(s: Session, rep: DayReplay) -> None:
    """Compute buy-and-hold and the returns by currency side over the replay's snapshot days
    once, as it finishes (DONE, or STOPPED with days replayed), and keep them in the
    definition. The caller commits."""
    snaps = common.snapshots(s, rep.account_id)
    if len(snaps) < 2:
        return
    rep.definition = {**rep.definition, **_finished_results(s, rep, snaps)}


FINISHED = ("DONE", "STOPPED")


def _needs_results(definition: dict | None) -> bool:
    """Whether a finished replay lacks today's stored buy-and-hold or sides (it finished
    before they were stored, or before a field was added)."""
    d = definition or {}
    bh, sides = d.get(BUY_AND_HOLD), d.get(SIDES)
    return (not isinstance(bh, dict) or "gain_cad" not in bh
            or not isinstance(sides, dict) or "moved_in" not in (sides.get("CAD") or {}))


def backfill_finished_results(session_factory: Callable[[], Session]) -> int:
    """Store buy-and-hold and the sides of investment replays that finished before they were
    stored, so opening one stops recomputing them: one short transaction per replay, busy
    replays skipped, failures logged. Safe to run again. Returns how many were stored."""
    with session_factory() as s:
        ids = [r.id for r in s.scalars(select(DayReplay).where(
            DayReplay.kind == "INVESTING", DayReplay.status.in_(FINISHED)).order_by(DayReplay.id))
            if _needs_results(r.definition)]
    stored = 0
    for rid in ids:
        try:
            with session_factory() as s:
                rep = s.get(DayReplay, rid)
                if (rep is None or rep.status in common.BUSY or rep.status not in FINISHED
                        or not _needs_results(rep.definition)):
                    continue
                store_buy_and_hold(s, rep)
                if not _needs_results(rep.definition):
                    s.commit()
                    stored += 1
        except Exception:
            log.exception("Could not store the results of replay %s", rid)
    return stored


def start_result_backfill(session_factory: Callable[[], Session]) -> threading.Thread:
    """Run `backfill_finished_results` in a background thread (app start: never blocks it)."""
    def go() -> None:
        try:
            backfill_finished_results(session_factory)
        except Exception:
            log.exception("Replay results backfill failed")

    thread = threading.Thread(target=go, name="replay-results-backfill", daemon=True)
    thread.start()
    return thread


def invest_result(s: Session, rep: DayReplay, *, full: bool = True) -> dict:
    """An investment replay's results: the common fields, buy-and-hold, and per month its
    buys and P&L (CAD, the change in value). `full` adds the value line and buy-and-hold's
    line, and the returns by currency side (`sides`, None while queued or running), computing
    buy-and-hold and the sides if they weren't stored at the finish; without it (list rows)
    only the stored buy-and-hold figures are given, None until the replay finishes."""
    snaps = common.snapshots(s, rep.account_id)
    series = common.value_series(snaps)
    stored = (rep.definition or {}).get(BUY_AND_HOLD)
    sides = None
    if full:
        # A queued or running replay is polled every 2 s: don't recompute until it has finished.
        # Replays finished before these were stored compute them on read (never written here;
        # the start-up backfill stores them).
        busy = rep.status in common.BUSY
        stored_sides = (rep.definition or {}).get(SIDES)
        computed = (None if busy or (stored and stored_sides)
                    else _finished_results(s, rep, snaps))
        bh = stored or (computed or {}).get(BUY_AND_HOLD)
        sides = None if busy else stored_sides or computed[SIDES]
    else:
        bh = None if stored is None else {k: v for k, v in stored.items() if k != "series"}
    if bh and snaps and bh.get("return_pct") is not None and bh.get("gain_cad") is None:
        # stored before the unrounded dollars were: from the 2-dp return
        gain_cad = snaps[0].total_cad * Decimal(bh["return_pct"]) / 100
        bh = {**bh, "gain_cad": str(cash(gain_cad)),
              "end_value_cad": str(cash(snaps[0].total_cad + gain_cad))}
    if full and bh and snaps and bh["series"] and "value_cad" not in bh["series"][0]:
        first = snaps[0].total_cad
        bh = {**bh, "series": [
            {**pt, "value_cad": str(cash(first * (1 + Decimal(pt["return_pct"]) / 100)))}
            for pt in bh["series"]]}
    trades = common.replay_trades(s, rep.account_id)
    buys: dict[str, int] = defaultdict(int)
    for t, _ in trades:
        if t.side in OPENING_SIDES:  # buys and shorts
            buys[t.fill_date.strftime("%Y-%m")] += 1
    pnl: dict[str, Decimal] = {}
    for d, x in common.daily_pnl(snaps, rep.start):
        key = d.strftime("%Y-%m")
        pnl[key] = pnl.get(key, Decimal(0)) + x
    rows = [{"month": m, "trades": buys.get(m, 0), "pnl_cad": str(cash(v))}
            for m, v in sorted(pnl.items())]
    out = {
        **common.result_fields(s, rep, series, trades),
        **common.replay_extras(s, rep, snaps),
        "months": rep.months,
        "buy_and_hold": bh,
        "trades_per_month": (str((Decimal(sum(buys.values())) / len(rows)).quantize(TWO))
                             if rows else None),
        "months_rows": rows,
    }
    if full:
        out["series"] = common.value_points(snaps, series)
        out["sides"] = sides
        out.update(common.live_details(trades, marks=True))
    return out


def replay_month(s: Session, replay_id: int, month: str) -> list[dict]:
    """The replay's trades in `month` ("YYYY-MM"), in fill order."""
    try:
        first = datetime.strptime(month, "%Y-%m").date()
    except (TypeError, ValueError):
        raise ValueError("month must be YYYY-MM") from None
    nxt = (first + timedelta(days=32)).replace(day=1)
    rep = get_replay(s, replay_id)
    return [common.trade_row(t, sym) for t, sym in common.replay_trades(
        s, rep.account_id, start=first, end=nxt - timedelta(days=1))]
