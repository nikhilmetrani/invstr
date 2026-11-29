"""What day replays (`day/replay.py`) and investment replays share: one replay at a time,
progress steps, stopping, the job's status handling, the hidden REPLAY account, the stock
lists, deleting a replay and giving way to the live day-trading loop.

Progress is a step text, a count (step_done of step_total) and an overall %: `begin` starts a
step, `advance` moves its count and commits. The owner can stop a replay (`stop_replay`); the
replay calls `check_stop` at its checks and `Stopped` ends it as STOPPED, keeping what it has
done.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from types import SimpleNamespace

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr import direction
from invstr.account_stocks import clean_stock_setting, watchlist_symbols
from invstr.accounts import (
    DaySettings,
    create_account,
    day_settings,
    delete_account,
    get_account,
    update_account,
)
from invstr.calendar import TORONTO, exchange_open, session_close_ts, session_open_ts
from invstr.data.store import last_close_on_or_before
from invstr.day.live import DAY_LOCK
from invstr.day.starter_list import STARTER_LIST
from invstr.models import (
    Account,
    AccountSnapshot,
    AccountStrategy,
    CashEntry,
    DayDailyBar,
    DayReplay,
    DayScan,
    IntradayBar,
    Order,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Symbol,
    Trade,
    Watchlist,
)
from invstr.money import cash, px, qty_str
from invstr.paper.cash import deposit
from invstr.paper.metrics import cumulative_returns, max_drawdown, pct, trade_stats
from invstr.paper.valuation import fx_on_or_before

logger = logging.getLogger(__name__)

BUSY = ("QUEUED", "RUNNING")
ALREADY_RUNNING = "a replay is already running"
INTERRUPTED = "interrupted by a restart"
KEPT = "prices fetched so far are kept"
STOPPED_BEFORE = "Stopped before it started"
START_CASH = (("CAD", Decimal(25000)), ("USD", Decimal(25000)))
POLL = 1  # seconds between lock checks
_SHORT_FIELDS = ("short_enabled", "short_margin_pct", "borrow_fee_pct", "short_stop_pct",
                 "max_short_pct")
_COPIED_ACCOUNT_FIELDS = ("risk_pct", "concentration_pct", "stop_pct", "commission_per_trade",
                          "fx_fee_kind", "fx_fee_value", *_SHORT_FIELDS)
_KIND_LABEL = {"DAY": "a day-trading account", "INVESTING": "an investing account"}

PRICES_STEP = "Getting prices"  # every price step's text starts with this
REPLAYING_STEP = "Replaying"
RECENT_TRADES = 3

_STEPS: dict[int, tuple[str, int, tuple[int, int], str]] = {}  # replay id -> current step


class ReplayError(Exception):
    """A replay can't go on; the text is shown as the replay's message."""


class Stopped(Exception):
    """The owner asked the replay to stop."""


@dataclass
class JobProgress:
    """What a replay's body reports back to `run_replay_job`: days replayed so far."""

    days_done: int = 0


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def busy(s: Session) -> bool:
    return s.scalar(select(DayReplay.id).where(DayReplay.status.in_(BUSY)).limit(1)) is not None


def get_replay(s: Session, replay_id: int) -> DayReplay:
    rep = s.get(DayReplay, replay_id)
    if rep is None:
        raise LookupError(f"replay {replay_id} not found")
    return rep


# --- progress and stopping ----------------------------------------------------------------


def check_stop(s: Session, replay_id: int) -> None:
    if s.scalar(select(DayReplay.stop_requested).where(DayReplay.id == replay_id)):
        raise Stopped


def begin(s: Session, rep: DayReplay, text: str, total: int, span: tuple[int, int],
          unit: str) -> None:
    """Start a step: its text, count (0 of `total` `unit`) and the overall % range it fills."""
    rep.step_started_at = utcnow()
    _STEPS[rep.id] = (text, total, span, unit)
    advance(s, rep, 0)


def advance(s: Session, rep: DayReplay, done: int) -> None:
    """The step's count is `done`; commits."""
    text, total, (lo, hi), unit = _STEPS[rep.id]
    rep.step_done, rep.step_total = done, total
    rep.progress = lo + (hi - lo) * done // total if total else hi
    rep.message = f"{text} ({done} of {total} {unit})" if total else text
    s.commit()


def stop_replay(s: Session, replay_id: int) -> DayReplay:
    """Ask a queued or running replay to stop; it stops at its next check. Flushes."""
    rep = get_replay(s, replay_id)
    if rep.status not in BUSY:
        raise ValueError("the replay isn't running")
    rep.stop_requested = True
    s.flush()
    return rep


# --- the job ------------------------------------------------------------------------------


def run_replay_job(session_factory: Callable[[], Session], replay_id: int,
                   body: Callable[[Session, DayReplay, JobProgress], None], *,
                   on_stopped: Callable[[Session, DayReplay], None] | None = None) -> None:
    """Run a QUEUED replay: RUNNING, then `body(s, rep, progress)`, which does the work and
    marks the replay DONE (keeping `progress.days_done` up to date). A stop asked before the
    start makes it STOPPED without running; `Stopped` from the body makes it STOPPED (after
    days were replayed, `on_stopped(s, rep)` runs before that commit), any other error
    FAILED with the error's text (what the body committed stays)."""
    with session_factory() as s:
        rep = s.get(DayReplay, replay_id)
        if rep is None or rep.status != "QUEUED":
            return
        if rep.stop_requested:
            rep.status, rep.finished_at, rep.message = "STOPPED", utcnow(), STOPPED_BEFORE
            s.commit()
            return
        rep.status, rep.started_at, rep.message = "RUNNING", utcnow(), "Starting"
        s.commit()
        progress = JobProgress()
        try:
            body(s, rep, progress)
        except Stopped:
            s.rollback()
            rep = s.get(DayReplay, replay_id)
            done = progress.days_done
            rep.status, rep.finished_at = "STOPPED", utcnow()
            rep.message = (f"Stopped after {done} replayed days; {KEPT}" if done
                           else f"Stopped while getting prices; {KEPT}")
            if done and on_stopped is not None:
                on_stopped(s, rep)
            s.commit()
        except Exception as e:
            logger.exception("replay %s failed", replay_id)
            s.rollback()
            rep = s.get(DayReplay, replay_id)
            rep.status, rep.finished_at = "FAILED", utcnow()
            rep.message = str(e) or type(e).__name__
            s.commit()
        finally:
            _STEPS.pop(replay_id, None)


def fail_interrupted(s: Session) -> int:
    """At app start: replays left QUEUED or RUNNING by a restart become FAILED. Flushes;
    returns how many."""
    reps = list(s.scalars(select(DayReplay).where(DayReplay.status.in_(BUSY))))
    for rep in reps:
        rep.status, rep.message, rep.finished_at = "FAILED", INTERRUPTED, utcnow()
    s.flush()
    return len(reps)


def delete_replay(s: Session, replay_id: int) -> None:
    """Delete a replay, its signals and its REPLAY account's ledger. Flushes."""
    rep = get_replay(s, replay_id)
    if rep.status in BUSY:
        raise ValueError("a running replay can't be deleted")
    sig_ids = select(Signal.id).where(Signal.replay_id == rep.id)
    s.execute(delete(SignalAction).where(SignalAction.signal_id.in_(sig_ids)))
    s.execute(update(Order).where(Order.signal_id.in_(sig_ids)).values(signal_id=None))
    s.execute(delete(Signal).where(Signal.replay_id == rep.id))  # they reference the replay
    delete_account(s, rep.account_id)


# --- the replay account and its stocks ----------------------------------------------------


def make_replay_account(s: Session, *, strategy: Strategy, start: date, name: str,
                        cash: tuple[tuple[str, Decimal], ...], settings_account_id: int | None,
                        kind: str) -> Account:
    """The replay's hidden REPLAY account: `cash` (currency, amount; zero amounts skipped)
    deposited the day before `start`, auto trading on, only `strategy` assigned. Settings are
    copied from `settings_account_id`, which must be of `kind` (DAY: also its day-trading
    settings), its short settings included; without one, a day replay has the day test
    defaults and an investment replay a new account's defaults, with shorting on when the
    strategy is SHORT. Flushes."""
    if kind not in _KIND_LABEL:
        raise ValueError("kind must be DAY or INVESTING")
    settings, fields = None, {}
    if settings_account_id is not None:
        src = get_account(s, settings_account_id)
        if src.kind != kind:
            raise ValueError(f"settings can only be copied from {_KIND_LABEL[kind]}")
        if kind == "DAY":
            ds = day_settings(s, settings_account_id)
            settings = {k: getattr(ds, k) for k in DaySettings.__dataclass_fields__
                        if k != "sell_at_close_from"}
        fields = {k: getattr(src, k) for k in _COPIED_ACCOUNT_FIELDS}
    if strategy.kind != kind:
        raise ValueError("the strategy's kind doesn't match the replay's kind")
    acc = create_account(s, name, kind="REPLAY", day_settings=settings)
    if kind == "INVESTING" and not fields:
        # create_account copied account 1's settings but set the day accounts' 0.5% risk;
        # an investment replay takes account 1's risk %, as a new INVESTING account does.
        template = s.get(Account, 1)
        if template is not None:
            fields = {"risk_pct": template.risk_pct}
    short = (strategy.definition or {}).get("direction") == direction.SHORT
    if settings_account_id is None and short:
        fields["short_enabled"] = True  # a short strategy's replay may short
    on = start - timedelta(days=1)
    for ccy, amount in cash:
        if amount > 0:
            deposit(s, amount, on, "Replay starting cash", account_id=acc.id, currency=ccy)
    update_account(s, acc.id, auto_trade=True, **fields)
    # added directly: set_account_strategies lets a REPLAY account hold DAY strategies only
    s.add(AccountStrategy(account_id=acc.id, strategy_id=strategy.id))
    s.flush()
    return acc


STOCKS = ("STRATEGY", "BROADER")  # the old stock lists, still accepted when starting
CHOICE = ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n")
DAY_TOP_N = 20  # scan picks a day per market for a day replay without a settings account
NO_STOCKS = "the replay has no stocks to buy: pick watchlists, the morning scan or the broader list"
NO_STOCKS_SCANNED = ("the replay has no stocks to buy: the morning scan is on only in markets the"
                     " strategy doesn't trade; scan the markets the strategy trades, or pick"
                     " watchlists or the broader list")


def stock_choice(s: Session, *, kind: str, settings_account_id: int | None,
                 strategy_markets: list[str], given: dict, stocks: str | None = None) -> dict:
    """A replay's stock choice: the `CHOICE` fields and `broader`. Prefilled from the settings
    account's choice (broader off), else every watchlist with the scan off (investing) or on
    in the strategy's markets with DAY_TOP_N picks (day); then the old `stocks` (BROADER is
    the broader list, or for a day replay that scans the scan's pool, which every scan uses
    now), then `given` (the fields that aren't None). ValueError for an invalid value or a
    choice with nothing to buy."""
    choice: dict = {"watchlists_all": True, "watchlist_ids": [], "scan_on": kind == "DAY",
                    "scan_markets": list(strategy_markets) if kind == "DAY" else ["US", "CA"],
                    "scan_top_n": DAY_TOP_N if kind == "DAY" else 10}
    src = None if settings_account_id is None else s.get(Account, settings_account_id)
    if src is not None and src.kind == kind:  # a wrong one is refused by make_replay_account
        choice = {k: copy.deepcopy(getattr(src, k)) for k in CHOICE}
    given = {k: v for k, v in given.items() if v is not None}
    broader = given.pop("broader", None)
    choice.update(clean_stock_setting(s, SimpleNamespace(**choice), given))
    if broader is None:
        if stocks is not None and stocks not in STOCKS:
            raise ValueError("stocks must be STRATEGY or BROADER")
        broader = stocks == "BROADER" and not (kind == "DAY" and choice["scan_on"])
    elif not isinstance(broader, bool):
        raise ValueError("broader must be true or false")
    choice["broader"] = broader
    if not (choice["watchlists_all"] or choice["watchlist_ids"] or choice["scan_on"]
            or broader):
        raise ValueError(NO_STOCKS)
    return choice


def set_stock_choice(rep: DayReplay, acc: Account, choice: dict) -> None:
    """Keep `choice` on the replay (`stocks` is BROADER for the broader list) and mirror its
    CHOICE fields on the replay's account."""
    for k in CHOICE:
        setattr(rep, k, copy.deepcopy(choice[k]))
        setattr(acc, k, copy.deepcopy(choice[k]))
    rep.broader = choice["broader"]
    rep.stocks = "BROADER" if choice["broader"] else "STRATEGY"


def choice_fields(rep: DayReplay) -> dict:
    """The replay's stock choice as JSON-ready values."""
    return {"watchlists_all": rep.watchlists_all, "watchlist_ids": list(rep.watchlist_ids),
            "scan_on": rep.scan_on, "scan_markets": list(rep.scan_markets),
            "scan_top_n": rep.scan_top_n, "broader": rep.broader}


def _in(s: Session, ids: set[int], currencies: set[str]) -> set[int]:
    return set(s.scalars(select(Symbol.id).where(Symbol.id.in_(ids),
                                                 Symbol.currency.in_(currencies))))


def fixed_stocks(s: Session, rep: DayReplay, currencies: set[str],
                 starter: list[tuple[str, str, str]] | None = None) -> set[int]:
    """The replay's stocks for its whole length, in `currencies`: its watchlists' stocks and,
    with `broader`, the starter list (`starter_stocks`, creating missing symbols). Flushes."""
    ids = watchlist_symbols(s, rep)
    if rep.broader:
        ids |= starter_stocks(s, currencies, starter)
    return _in(s, ids, currencies)


def scan_pool(s: Session, rep: DayReplay, currencies: set[str],
              starter: list[tuple[str, str, str]] | None = None) -> set[int]:
    """What a replay's morning scan ranks each day, in `currencies`: the starter list (S&P 500
    + TSX 60, missing symbols created), every stock a live morning scan picked, and the
    replay's watchlist stocks. Flushes."""
    ids = starter_stocks(s, currencies, starter)
    ids |= set(s.scalars(select(DayScan.symbol_id).distinct()))
    ids |= watchlist_symbols(s, rep)
    return _in(s, ids, currencies)


def choice_text(s: Session, rep: DayReplay) -> str:
    """The stock choice in words: the watchlists (with their stock count), the scan's markets
    and picks a day, the broader list."""
    parts = []
    n = len(watchlist_symbols(s, rep))
    count = f"({n} {'stock' if n == 1 else 'stocks'})"
    if rep.watchlists_all:
        parts.append(f"all watchlists {count}")
    elif rep.watchlist_ids:
        names = list(s.scalars(select(Watchlist.name).where(Watchlist.id.in_(rep.watchlist_ids))
                               .order_by(Watchlist.name)))
        parts.append(f"watchlists {', '.join(names)} {count}")
    if rep.scan_on:
        parts.append(f"morning scan {' + '.join(rep.scan_markets)}, top {rep.scan_top_n} "
                     "a day per market")
    if rep.broader:
        parts.append("broader list (S&P 500 + TSX 60)")
    return "; ".join(parts) or "none"


def starter_stocks(s: Session, currencies: set[str],
                   starter: list[tuple[str, str, str]] | None = None) -> set[int]:
    """Symbol ids of the starter list (S&P 500 + TSX 60, or `starter`) in `currencies`,
    creating the missing symbols (never adding them to a watchlist). Flushes."""
    ids: set[int] = set()
    for ticker, ccy, exchange in STARTER_LIST if starter is None else starter:
        if ccy not in currencies:
            continue
        sym = s.scalar(select(Symbol).where(Symbol.ticker == ticker, Symbol.currency == ccy))
        if sym is None:
            sym = Symbol(ticker=ticker, currency=ccy, exchange=exchange, name="")
            s.add(sym)
            s.flush()
        ids.add(sym.id)
    return ids


# --- the live loop goes first -------------------------------------------------------------


def _market_hours(now: datetime) -> bool:
    now_utc = now.astimezone(UTC).replace(tzinfo=None)
    day = now.astimezone(TORONTO).date()
    return any(exchange_open(c, day) and session_open_ts(c, day) <= now_utc
               < session_close_ts(c, day) for c in ("USD", "CAD"))


def give_way(clock: Callable[[], datetime], sleep: Callable[[float], None]) -> None:
    """During market hours, wait while the live loop holds DAY_LOCK (never taken here)."""
    if not _market_hours(clock()):
        return
    while DAY_LOCK.locked():
        sleep(POLL)


# --- results ------------------------------------------------------------------------------


def dec_str(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def _iso(x: date | datetime | None) -> str | None:
    return None if x is None else x.isoformat()


def replay_trades(s: Session, account_id: int, *, start: date | None = None,
                  end: date | None = None) -> list[tuple[Trade, Symbol]]:
    """The account's trades (with their stock) filled from `start` through `end`, in fill
    order."""
    q = (select(Trade, Symbol).join(Position, Position.id == Trade.position_id)
         .join(Symbol, Symbol.id == Position.symbol_id)
         .where(Position.account_id == account_id))
    if start is not None:
        q = q.where(Trade.fill_date >= start)
    if end is not None:
        q = q.where(Trade.fill_date <= end)
    return list(s.execute(q.order_by(Trade.filled_at, Trade.id)).all())


def trade_row(t: Trade, sym: Symbol) -> dict:
    """One replay trade for the drill-down (times in Toronto)."""
    return {"id": t.id, "date": t.fill_date.isoformat(), "at": _iso(t.filled_at),
            "filled_at": _iso(t.filled_at),
            "time": None if t.filled_at is None else t.filled_at.replace(tzinfo=UTC)
            .astimezone(TORONTO).strftime("%H:%M"),
            "symbol_id": sym.id, "ticker": sym.ticker, "currency": sym.currency,
            "side": t.side, "shares": qty_str(t.shares), "price": str(t.price),
            "reason": t.reason, "pnl": dec_str(t.realized_pnl)}


def _toronto_iso(t: datetime) -> str:
    return t.replace(tzinfo=UTC).astimezone(TORONTO).replace(tzinfo=None).isoformat()


def _last_day(s: Session, rep: DayReplay) -> date:
    """The last day the replay ran: its account's last snapshot (a stopped replay ends before
    `rep.end`), else `rep.end`."""
    snaps = snapshots(s, rep.account_id)
    return min(snaps[-1].date, rep.end) if snaps else rep.end


def _open_mark(s: Session, day: bool, symbol_id: int,
               last_day: date) -> tuple[Decimal | None, datetime | None]:
    """The price of a stock still held after the replay's last day, and when it was struck
    (day replays, from a minute bar): investment replays take the last daily close on or
    before `last_day`; day replays the last minute bar through the end of `last_day`
    (Toronto), else the last stored daily close."""
    if not day:
        bar = last_close_on_or_before(s, symbol_id, last_day)
        return (None if bar is None else Decimal(str(bar.close))), None
    until = datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=TORONTO)
    bar = s.scalar(select(IntradayBar).where(
        IntradayBar.symbol_id == symbol_id,
        IntradayBar.ts < until.astimezone(UTC).replace(tzinfo=None))
        .order_by(IntradayBar.ts.desc()).limit(1))
    if bar is not None:
        return Decimal(str(bar.close)), bar.ts
    daily = s.scalar(select(DayDailyBar).where(
        DayDailyBar.symbol_id == symbol_id, DayDailyBar.date <= last_day)
        .order_by(DayDailyBar.date.desc()).limit(1))
    return (None if daily is None else Decimal(str(daily.close))), None


def replay_positions(s: Session, rep: DayReplay) -> list[dict]:
    """The replay's positions (see account_positions), marked after its last day."""
    return account_positions(s, rep.account_id, day=rep.kind == "DAY", last_day=_last_day(s, rep))


def _borrow_fees_cad(s: Session, account_id: int) -> dict[int, Decimal | None]:
    """The account's borrow fees per position, in CAD at each fee day's rate (negative);
    None for a position with a USD fee on a day without a USD/CAD rate."""
    rates: dict[date, Decimal | None] = {}
    out: dict[int, Decimal | None] = {}
    for pid, ccy, on, amount in s.execute(
            select(CashEntry.position_id, CashEntry.currency, CashEntry.date, CashEntry.amount)
            .where(CashEntry.account_id == account_id, CashEntry.kind == "BORROW_FEE",
                   CashEntry.position_id.is_not(None))):
        if ccy == "CAD":
            rate: Decimal | None = Decimal(1)
        else:
            if on not in rates:
                at = fx_on_or_before(s, on)
                rates[on] = None if at is None else at.rate
            rate = rates[on]
        so_far = out.get(pid, Decimal(0))
        out[pid] = None if rate is None or so_far is None else so_far + amount * rate
    return out


def account_positions(s: Session, account_id: int, *, day: bool, last_day: date,
                      since: date | None = None) -> list[dict]:
    """An account's positions, one row each (every opening trade of it, a buy or a short,
    with its closing ones), by first opening time then position id; with `since`, only those
    still held on or after it. `direction` is LONG or SHORT; the buy/sell fields are the
    opening and closing trades in either direction. Closed: result is the closing trades'
    realized P&L in CAD. Still open after `last_day`: marked at the last close (day accounts:
    the last minute bar) by `direction.gain`, plus what partial closes realized. A
    position's borrow fees are taken off its result (None when a fee day has no USD/CAD
    rate). Money in CAD is trade amount times the trade's own FX rate (no commission). An
    imported holding (no buy trade) counts as bought on its import date at its average cost,
    `imported` true; holdings a later import replaced are left out. `day` gives times and minutes held."""
    by_pos: dict[int, list[tuple[Trade, Symbol]]] = {}
    for t, sym in replay_trades(s, account_id):
        by_pos.setdefault(t.position_id, []).append((t, sym))
    positions = {p.id: p for p in s.scalars(select(Position).where(
        Position.account_id == account_id, Position.status != "REPLACED"))}
    for p in positions.values():
        if p.source == "IMPORT" and not any(t.side == "BUY" for t, _ in by_pos.get(p.id, [])):
            sold = sum((t.shares for t, _ in by_pos.get(p.id, []) if t.side == "SELL"), Decimal(0))
            sym = s.get(Symbol, p.symbol_id)
            at = fx_on_or_before(s, p.opened_on)
            rate = Decimal(1) if sym.currency == "CAD" or at is None else at.rate
            # a stand-in buy for the drill-down only: never added to the session
            buy = Trade(position_id=p.id, side="BUY", shares=p.shares + sold, price=p.avg_cost,
                        currency=sym.currency, fill_date=p.opened_on, reason="IMPORT",
                        fx_rate=rate, filled_at=None)
            by_pos.setdefault(p.id, []).insert(0, (buy, sym))
    fx = fx_on_or_before(s, last_day)
    fees = _borrow_fees_cad(s, account_id)
    rows = []
    for pid, items in by_pos.items():
        if pid not in positions:
            continue
        dirn = positions[pid].direction or direction.LONG
        opens = [t for t, _ in items if t.side == direction.OPEN_SIDE[dirn]]
        closes = [t for t, _ in items if t.side == direction.CLOSE_SIDE[dirn]]
        if not opens:
            continue
        sym = items[0][1]
        first = opens[0]
        bought = sum((t.shares for t in opens), Decimal(0))
        cost_ccy = sum((t.shares * t.price for t in opens), Decimal(0))
        cost_cad = sum((t.shares * t.price * t.fx_rate for t in opens), Decimal(0))
        sold = sum((t.shares for t in closes), Decimal(0))
        realized = sum(((t.realized_pnl or Decimal(0)) * t.fx_rate for t in closes), Decimal(0))
        fee = fees.get(pid, Decimal(0))
        is_open = bought - sold > 0
        last = closes[-1] if closes else None
        result: Decimal | None = None if fee is None else realized + fee
        sold_at = sold_date = sell_price = None
        marked_at = None
        if is_open:
            mark, marked_at = _open_mark(s, day, sym.id, last_day)
            rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else None)
            if mark is None or rate is None or result is None:
                result = None
            else:
                left = bought - sold
                # unrounded before the rate, so a long's result is as it always was
                result += direction.gain(dirn, left, cost_ccy / bought, mark) * rate
            held_to = last_day
        else:
            held_to = last.fill_date
            sold_date = last.fill_date.isoformat()
            sold_at = _toronto_iso(last.filled_at) if day and last.filled_at else sold_date
            sell_price = str(px(sum((t.shares * t.price for t in closes), Decimal(0)) / sold))
        end_at = last.filled_at if last else marked_at
        minutes = None
        if day and first.filled_at and end_at:
            minutes = max(0, int((end_at - first.filled_at).total_seconds() // 60))
        bought_date = first.fill_date
        if since is not None and (held_to if is_open else last.fill_date) < since:
            continue
        rows.append({
            "position_id": pid, "imported": first.reason == "IMPORT", "symbol_id": sym.id, "ticker": sym.ticker,
            "currency": sym.currency, "open": is_open, "direction": dirn,
            "bought_at": (_toronto_iso(first.filled_at) if day and first.filled_at
                          else bought_date.isoformat()),
            "bought_date": bought_date.isoformat(), "sold_at": sold_at, "sold_date": sold_date,
            "group": bought_date.isoformat() if day else bought_date.strftime("%Y-%m"),
            "held_days": (held_to - bought_date).days, "held_minutes": minutes,
            "shares": qty_str(bought), "buy_price": str(px(cost_ccy / bought)),
            "sell_price": sell_price, "cost_cad": str(cash(cost_cad)),
            "result_cad": None if result is None else str(cash(result)),
            "result_pct": (None if result is None or not cost_cad
                           else str((result / cost_cad * 100).quantize(Decimal("0.01")))),
            "exit": "OPEN" if is_open else last.reason,
            "_key": (bought_date, first.filled_at or datetime.min, pid),
        })
    rows.sort(key=lambda r: r["_key"])
    for r in rows:
        del r["_key"]
    return rows


def snapshots(s: Session, account_id: int) -> list[AccountSnapshot]:
    return list(s.scalars(select(AccountSnapshot).where(
        AccountSnapshot.account_id == account_id).order_by(AccountSnapshot.date)))


def value_series(snaps: list[AccountSnapshot]) -> list[tuple[date, Decimal]]:
    """Cumulative return % per snapshot (deposits taken out)."""
    return cumulative_returns([(x.date, x.total_cad, x.net_deposits_cad) for x in snaps])


def daily_pnl(snaps: list[AccountSnapshot], start: date) -> list[tuple[date, Decimal]]:
    """(day, CAD change in value less deposits) for each snapshot from `start`."""
    out = []
    for prev, x in pairwise(snaps):
        if x.date >= start:
            out.append((x.date, cash((x.total_cad - prev.total_cad)
                                     - (x.net_deposits_cad - prev.net_deposits_cad))))
    return out


def phase_of(rep: DayReplay) -> str | None:
    """PRICES while a busy replay is on a price step, REPLAYING while it replays, else None
    (read from the stored message, so it works from any thread)."""
    if rep.status not in BUSY:
        return None
    if rep.message.startswith(PRICES_STEP):
        return "PRICES"
    if rep.message.startswith(REPLAYING_STEP):
        return "REPLAYING"
    return None


def trade_item(t: Trade, sym: Symbol) -> dict:
    """One fill as the live view shows it; a sell's or cover's result % is its price against
    the position's average cost at the fill (sign flipped for a cover), else None."""
    res = None
    if t.side in direction.CLOSING_SIDES and t.avg_cost:
        res = str(pct(direction.sign(direction.DIRECTION_OF[t.side])
                      * (t.price / t.avg_cost - 1) * 100))
    return {"date": t.fill_date.isoformat(), "side": t.side, "ticker": sym.ticker,
            "shares": qty_str(t.shares), "price": str(t.price),
            "currency": sym.currency, "result_pct": res}


def live_details(trades: list[tuple[Trade, Symbol]], *, marks: bool) -> dict:
    """The last fills (newest first) and, for investment replays, every fill in order
    (for the graph marks and their tooltips)."""
    out: dict = {"recent_trades": [trade_item(t, sym) for t, sym in reversed(trades[-RECENT_TRADES:])]}
    if marks:
        out["trade_marks"] = [trade_item(t, sym) for t, sym in trades]
    return out


def result_fields(s: Session, rep: DayReplay, series: list[tuple[date, Decimal]],
                  trades: list[tuple[Trade, Symbol]]) -> dict:
    """What every replay's result has: its status and progress, return % (first snapshot to
    last), largest drop, win rate, average win/loss %, closed trades. Decimals as strings."""
    st = s.get(Strategy, rep.strategy_id)
    stats = trade_stats([t for t, _ in trades])
    return {
        "id": rep.id, "kind": rep.kind, "stocks": rep.stocks, **choice_fields(rep),
        "strategy_id": rep.strategy_id,
        "strategy": st.name if st else None, "account_id": rep.account_id,
        "days_requested": rep.days, "start": rep.start.isoformat(), "end": rep.end.isoformat(),
        "status": rep.status, "progress": rep.progress, "message": rep.message,
        "phase": phase_of(rep), "trade_count": len(trades),
        "source_note": rep.source_note, "step_done": rep.step_done,
        "step_total": rep.step_total, "step_started_at": _iso(rep.step_started_at),
        "stop_requested": bool(rep.stop_requested),
        "created_by": rep.created_by, "reason": rep.reason,
        "started_at": _iso(rep.started_at), "finished_at": _iso(rep.finished_at),
        "return_pct": str(pct(series[-1][1])) if len(series) > 1 else None,
        "largest_drop_pct": str(max_drawdown(series)) if len(series) > 1 else None,
        "win_rate": dec_str(stats.win_rate), "avg_win_pct": dec_str(stats.avg_gain_pct),
        "avg_loss_pct": dec_str(stats.avg_loss_pct), "closed_trades": stats.closed,
    }


SPARK_POINTS = 60


def spark(series: list[tuple[date, Decimal]], n: int = SPARK_POINTS) -> list[str]:
    """The return % strings of at most `n` points sampled evenly from `series`, always with
    the first and last; empty with fewer than 2 points."""
    if len(series) < 2:
        return []
    if len(series) <= n:
        picks = range(len(series))
    else:
        last = len(series) - 1
        picks = [i * last // (n - 1) for i in range(n)]
    return [str(pct(series[i][1])) for i in picks]


def value_points(snaps: list[AccountSnapshot],
                 series: list[tuple[date, Decimal]]) -> list[dict]:
    """The value line: per point its date, return % and the account's value in CAD."""
    total = {x.date: x.total_cad for x in snaps}
    return [{"date": d.isoformat(), "return_pct": str(pct(r)), "value_cad": str(cash(total[d]))}
            for d, r in series]


def replay_extras(s: Session, rep: DayReplay, snaps: list[AccountSnapshot]) -> dict:
    """The fields both kinds of replay give the Replays page: a sparkline of the return, the
    end value, the starting cash, the stock count, the account's settings, and for an
    investment replay the rules it ran with and whether the strategy's rules changed since."""
    from invstr.paper.replay import RESERVED, STOCK_IDS  # it imports this module

    acc = s.get(Account, rep.account_id)
    st = s.get(Strategy, rep.strategy_id)
    start_cash = dict(START_CASH)
    invest = rep.kind == "INVESTING"
    rules = ({k: v for k, v in (rep.definition or {}).items() if k not in RESERVED}
             if invest else None)
    return {
        "spark": spark(value_series(snaps)),
        "end_value_cad": str(cash(snaps[-1].total_cad)) if snaps else None,
        "start_value_cad": str(cash(snaps[0].total_cad)) if snaps else None,
        "gain_cad": str(cash(snaps[-1].total_cad - snaps[0].total_cad
                             - (snaps[-1].net_deposits_cad - snaps[0].net_deposits_cad))) if snaps else None,
        "cash_cad": str(cash(rep.cash_cad if rep.cash_cad is not None else start_cash["CAD"])),
        "cash_usd": str(cash(rep.cash_usd if rep.cash_usd is not None else start_cash["USD"])),
        "stock_count": len((rep.definition or {}).get(STOCK_IDS, [])) if invest else None,
        "settings": None if acc is None else {
            "risk_pct": str(acc.risk_pct), "concentration_pct": str(acc.concentration_pct),
            "stop_pct": str(acc.stop_pct), "commission_per_trade": str(acc.commission_per_trade),
            "fx_fee_kind": acc.fx_fee_kind, "fx_fee_value": str(acc.fx_fee_value),
            "short_enabled": acc.short_enabled, "short_margin_pct": str(acc.short_margin_pct),
            "borrow_fee_pct": str(acc.borrow_fee_pct), "short_stop_pct": str(acc.short_stop_pct),
            "max_short_pct": None if acc.max_short_pct is None else str(acc.max_short_pct)},
        "strategy_kind": st.kind if st else None,
        "rules_changed": rules != st.definition if invest and st else None,
        "rules": rules,
    }
