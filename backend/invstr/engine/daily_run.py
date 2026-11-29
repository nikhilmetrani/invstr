"""The daily run for one market date, and catch-up over every missed run day.

Each day is processed in date order: fetch FX and bars; for each account in id order, fill
its pending orders (sells, then buys in placement order), process its stops, place margin
call covers and charge borrow fees on its shorts; generate
signals once; snapshot every account. A day that ended OK is never processed again, so
re-running a day cannot duplicate fills, signals or snapshots; PARTIAL and FAILED days
are retried by the next catch-up.

Splits: bars are split-adjusted, so when ensure_bars rewrites a symbol's history and
reports a clean split ratio, every OPEN position in it is re-expressed in post-split units
(shares x ratio to 4 decimal places; avg_cost and stop / ratio) before fills and stops, and
so is every PENDING order (shares the same way, cancelled at 0; limit and PRICE stop /
ratio). The adjustment commits together
with the rewritten bars, so a later failure of the day cannot leave new bars with old
shares.
A history change without a clean ratio is flagged and that symbol's stops are skipped for
the day, including on reruns of the day.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.account_stocks import scan_stored, scan_symbols
from invstr.accounts import list_accounts
from invstr.calendar import exchange_open, is_run_day, latest_completed_session, run_days
from invstr.data.breaker import ibkr_tripped, with_ibkr_breaker
from invstr.data.store import ensure_bars, ensure_fx, last_close_on_or_before
from invstr.data.types import BarSource
from invstr.day.scan import MARKET_CURRENCY, scanning_accounts
from invstr.engine.signals import generate_signals, universe
from invstr.models import Account, Bar, Order, Position, Run, Symbol
from invstr.paper.autotrade import auto_trade
from invstr.paper.borrow import charge_borrow_fees
from invstr.paper.margin import MARGIN_CALL_NOTE, margin_calls
from invstr.paper.orders import fill_orders_for
from invstr.paper.plans import evaluate_plans
from invstr.paper.positions import apply_split
from invstr.paper.stops import process_stops
from invstr.paper.valuation import snapshot

log = logging.getLogger(__name__)

FX_SYMBOL = "USD.CAD"
IBKR_FALLBACK_NOTE = "IBKR unavailable, used fallback"
STALE_FX = "stale FX rate from"
HISTORY_CHANGED = "price history changed for {} — check position"
PARTIAL_RETRY_DAYS = 5  # PARTIAL days are retried only within the last 5 run days
_RECENT_SEARCH_DAYS = 20  # calendar days that always contain 5 run days


class RunInProgress(Exception):
    """catch_up was skipped because another run holds the lock."""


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


def _scan_accounts(s: Session) -> list[Account]:
    """Investing accounts using a morning scan (their picks join the day's stocks)."""
    return [acc for acc in scanning_accounts(s) if acc.kind == "INVESTING"]


def _scan_picks(s: Session, d: date) -> set[int]:
    """The stored morning scan picks of `d` that investing accounts with the scan on use."""
    return set().union(*(scan_symbols(s, acc, d) for acc in _scan_accounts(s)))


def _no_scan_note(s: Session, d: date) -> str | None:
    """The run note when an investing account scans a market open on `d` and no morning scan
    of `d` is stored for its markets: that day it buys from its watchlists only."""
    for acc in _scan_accounts(s):
        markets = [m for m in acc.scan_markets if exchange_open(MARKET_CURRENCY[m], d)]
        if markets and not scan_stored(s, d, markets):
            return f"No morning scan stored for {d.isoformat()}; watchlists only"
    return None


def _day_symbols(s: Session, d: date | None = None) -> list[Symbol]:
    """Universe (watchlists) + symbols of open positions + symbols of pending orders, and with
    `d` that day's scan picks of investing accounts with the scan on."""
    ids = {sym.id for sym in universe(s)}
    if d is not None:
        ids |= _scan_picks(s, d)
    live = select(Account.id).where(Account.kind != "REPLAY")  # replays fetch their own
    ids |= set(s.scalars(select(Position.symbol_id).where(
        Position.status == "OPEN", Position.account_id.in_(live))))
    ids |= set(s.scalars(select(Order.symbol_id).where(
        Order.status == "PENDING", Order.account_id.in_(live))))
    if not ids:
        return []
    return list(s.scalars(select(Symbol).where(Symbol.id.in_(ids)).order_by(Symbol.id)))


def backfill_bars(s: Session, symbols: list[Symbol], through: date,
                  sources: list[BarSource]) -> list[str]:
    """Fetch history through `through` for the symbols that have no stored bar yet.

    Returns the tickers still without any bar on or before `through`. Flushes; the caller
    commits. The caller must hold RUN_LOCK: the fetch uses the runs' data sources (the
    runs' IBKR client id). A symbol with no stored bar has nothing to split-adjust, so no
    position or order is touched.
    """
    missing: list[str] = []
    for sym in symbols:
        if last_close_on_or_before(s, sym.id, through) is not None:
            continue
        if s.scalar(select(Bar.date).where(Bar.symbol_id == sym.id).limit(1)) is None:
            ensure_bars(s, sym, through, sources)
        if last_close_on_or_before(s, sym.id, through) is None:
            missing.append(sym.ticker)
    return missing


def _ratio_label(r) -> str:
    return f"{r.numerator}:{r.denominator}"


def _flagged_earlier(s: Session, d: date) -> set[str]:
    """Tickers an earlier attempt at `d` flagged with an unexplained history change."""
    out: set[str] = set()
    for sources in s.scalars(select(Run.sources).where(Run.market_date == d)):
        for e in sources or []:
            if isinstance(e, dict) and e.get("history_changed"):
                out.add(e.get("symbol"))
    return out


def _later_day_done(s: Session, d: date) -> bool:
    return s.scalar(select(Run.id).where(
        Run.market_date > d, Run.status.in_(("OK", "PARTIAL"))).limit(1)) is not None


def run_day(s: Session, d: date, sources: list[BarSource], *, late: bool) -> Run:
    """Process market date `d`; returns its Run. Commits on success.

    Takes no lock: callers (scheduler, API) must go through `catch_up`, which serializes
    runs with RUN_LOCK and keeps days in order.

    Market data (FX, bars) is committed as it is fetched, so the write lock is never held
    across network calls and a retry need not refetch. The ledger work (every account's
    fills, stops, margin calls, borrow fees, auto trading, plans and snapshot, plus signals)
    and the Run row commit together in one short transaction. Margin calls, like auto
    trading, are skipped on a retried day older than a processed one. On any error that transaction is rolled back, a FAILED Run is written,
    and the error re-raised.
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
    notes: list[str] = []
    sources = with_ibkr_breaker(sources)  # no-op when catch_up already wrapped it
    try:
        fx = ensure_fx(s, d, sources)
        s.commit()
        used.append({"symbol": FX_SYMBOL, "source": fx.source})
        missing: list[str] = []
        flagged = _flagged_earlier(s, d)
        changed: list[Symbol] = []
        # Scan picks nothing else needs: fetched without making the day PARTIAL, and those
        # with no stored bar yet through the backfill (full history) after the others.
        base = {sym.id for sym in _day_symbols(s)}
        symbols = _day_symbols(s, d)
        pick_ids = {sym.id for sym in symbols} - base
        new_picks = [sym for sym in symbols if sym.id in pick_ids and s.scalar(
            select(Bar.date).where(Bar.symbol_id == sym.id).limit(1)) is None]
        no_price: list[str] = []
        for sym in symbols:
            if sym in new_picks:
                continue
            r = ensure_bars(s, sym, d, sources)
            entry = {"symbol": sym.ticker,
                     "source": r.source or (None if r.missing else "cache")}
            if r.split_ratio is not None and apply_split(s, sym.id, r.split_ratio, on=d):
                notes.append(f"split {sym.ticker} {_ratio_label(r.split_ratio)} "
                             "applied to positions")
            if r.history_changed or sym.ticker in flagged:
                entry["history_changed"] = True  # recorded so reruns of d keep skipping
                changed.append(sym)
            s.commit()  # bars and any split adjustment of positions together
            used.append(entry)
            if r.missing:
                (no_price if sym.id in pick_ids else missing).append(sym.ticker)
        if new_picks:
            no_price += backfill_bars(s, new_picks, d, sources)
            s.commit()
        if no_price:
            notes.append(f"no prices for scan picks: {', '.join(no_price)}")
        if (note := _no_scan_note(s, d)) is not None:
            notes.append(note)

        if ibkr_tripped(sources):
            notes.append(IBKR_FALLBACK_NOTE)
        open_ids = set(s.scalars(select(Position.symbol_id).where(Position.status == "OPEN")))
        changed = [sym for sym in changed if sym.id in open_ids]

        listed = list_accounts(s)  # REPLAY accounts are hidden
        accounts = [a.id for a in listed if a.kind == "INVESTING"]  # DAY accounts trade intraday
        skip = {sym.id for sym in changed}
        later_done = _later_day_done(s, d)
        for account_id in accounts:
            fill_orders_for(s, d, fx, account_id=account_id)
            process_stops(s, d, fx, account_id=account_id, skip_symbols=skip)
            if not later_done:  # a retried older day must not cover on a stale close
                notes += margin_calls(s, d, account_id=account_id,
                                      skip_symbols=skip)  # notes, never PARTIAL
            charge_borrow_fees(s, d, account_id=account_id, skip_symbols=skip)  # once per day
        generate_signals(s, d, late=late)
        if not later_done:  # a retried older day must not trade on stale signals
            for account_id in accounts:
                notes += auto_trade(s, d, account_id=account_id)  # no-op unless auto_trade is on
            for account_id in accounts:
                notes += evaluate_plans(s, d, account_id=account_id)
        for account in listed:
            snapshot(s, d, fx, account_id=account.id)

        problems = []
        if missing:
            problems.append(f"missing bars: {', '.join(missing)}")
        if fx.stale:
            problems.append(f"{STALE_FX} {fx.rate_date.isoformat()}")
        problems += [HISTORY_CHANGED.format(sym.ticker) for sym in changed]
        run = Run(
            market_date=d, started_at=started, finished_at=_utcnow(),
            status="PARTIAL" if problems else "OK", sources=used, late=late,
            missing_symbols=missing, message="; ".join(problems + notes),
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
                message="; ".join([f"{type(e).__name__}: {e}", *notes]),
            ))
            s.commit()
        except Exception:
            s.rollback()
            log.exception("could not record FAILED run for %s", d)
        raise


def run_issues(message: str) -> tuple[date | None, list[str]]:
    """(stale FX rate date, tickers whose price history changed) read from a run message."""
    fx_date = None
    changed = []
    history = re.compile("^" + re.escape(HISTORY_CHANGED).replace(r"\{\}", "(.+)") + "$")
    for part in (message or "").split("; "):
        part = part.strip()
        if part.startswith(STALE_FX):
            try:
                fx_date = date.fromisoformat(part[len(STALE_FX):].strip())
            except ValueError:
                pass
        elif m := history.match(part):
            changed.append(m.group(1))
    return fx_date, changed


_MARGIN_CALL = re.compile("^" + re.escape(MARGIN_CALL_NOTE)
                          .replace(r"\{ticker\}", "(?P<ticker>.+?)")
                          .replace(r"\{account\}", "(?P<account>.+)") + "$")


def margin_call_issues(message: str) -> list[tuple[str, str]]:
    """(ticker, account name) of each margin call noted in a run message."""
    return [(m.group("ticker"), m.group("account"))
            for part in (message or "").split("; ")
            if (m := _MARGIN_CALL.match(part.strip()))]


def worth_retrying(run: Run) -> bool:
    """FAILED, or PARTIAL for a reason a later fetch may fix (missing bars, stale FX)."""
    if run.status == "FAILED":
        return True
    return run.status == "PARTIAL" and (
        bool(run.missing_symbols) or STALE_FX in (run.message or ""))


def _latest_attempts(s: Session) -> dict[date, str]:
    """Status of the most recent attempt for each market date."""
    out: dict[date, str] = {}
    for d, status in s.execute(select(Run.market_date, Run.status).order_by(Run.id)):
        out[d] = status
    return out


def days_to_run(s: Session, now: datetime) -> list[date]:
    """Outstanding run days through the latest completed session, ascending.

    The window starts after the newest market date whose latest attempt is OK or PARTIAL,
    so FAILED days after it are retried (and block later days, see catch_up). PARTIAL days
    are re-included only within the last PARTIAL_RETRY_DAYS run days, which bounds the work
    when a symbol never gets a bar. If every attempt so far FAILED, the window starts at
    the first attempted day; with no run at all, only the latest completed session runs.
    """
    latest = latest_completed_session(now)
    if latest is None:
        return []
    attempts = _latest_attempts(s)
    done = [d for d, st in attempts.items() if st in ("OK", "PARTIAL")]
    if done:
        start = max(done) + timedelta(days=1)
    elif attempts:
        start = min(attempts)
    else:
        start = latest
    days = set(run_days(start, latest))
    recent = run_days(latest - timedelta(days=_RECENT_SEARCH_DAYS), latest)
    days |= {d for d in recent[-PARTIAL_RETRY_DAYS:] if attempts.get(d) == "PARTIAL"}
    return sorted(days)


def _ran_on_time(s: Session, d: date) -> bool:
    return s.scalar(select(Run.id).where(
        Run.market_date == d, Run.status != "FAILED", Run.late.is_(False)).limit(1)) is not None


def _backfill_new_symbols(session_factory: Callable[[], Session],
                          sources: list[BarSource]) -> None:
    """Fetch history for run symbols and any symbol with no bar yet, through the latest OK
    market date, so a symbol added since (a new watchlist item, a search) gets a price
    without waiting for the next market day. Never fails the catch-up."""
    with session_factory() as s:
        through = s.scalar(select(func.max(Run.market_date)).where(Run.status == "OK"))
        if through is None:
            return
        no_bars = select(Symbol).where(~select(Bar.date).where(
            Bar.symbol_id == Symbol.id).exists())
        symbols = {sym.id: sym for sym in _day_symbols(s)}
        symbols |= {sym.id: sym for sym in s.scalars(no_bars)}
        try:
            backfill_bars(s, sorted(symbols.values(), key=lambda x: x.id), through, sources)
            refresh_latest_signals(s)
            s.commit()
        except Exception:  # the days themselves already committed
            s.rollback()
            log.exception("bar backfill after catch-up failed")


def refresh_latest_signals(s: Session) -> None:
    """Evaluate signals again on the latest OK run day's close, so a stock added to a
    watchlist since that run gets its signal now, not after the next run. Idempotent (signals
    are upserted; who acted on them is kept). The caller holds RUN_LOCK and commits."""
    run = s.scalar(select(Run).where(Run.status == "OK")
                   .order_by(Run.market_date.desc(), Run.id.desc()).limit(1))
    if run is not None:
        generate_signals(s, run.market_date, late=run.late)


def catch_up(session_factory: Callable[[], Session], now: datetime,
             sources: list[BarSource]) -> list[Run]:
    """Run every outstanding day in ascending order, each in its own session.

    All but the last day are late (unless the day already ran on time and is being
    retried). Stops at the first FAILED day so later days never run before it. Raises
    RunInProgress, doing nothing, if another catch-up holds the lock.
    """
    if not RUN_LOCK.acquire():
        log.info("catch-up skipped: a run is already in progress")
        raise RunInProgress("a run is already in progress")
    try:
        with session_factory() as s:
            days = days_to_run(s, now)
        # One breaker for the whole catch-up: once IBKR has failed 3 times in a row,
        # the remaining days go straight to the fallback.
        sources = with_ibkr_breaker(sources)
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
        _backfill_new_symbols(session_factory, sources)
        return out
    finally:
        RUN_LOCK.release()
