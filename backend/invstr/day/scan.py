"""The morning scan and what each day account watches (spec 3.3).

The scan asks the first intraday source that can (IBKR, then Yahoo) for each needed market's
stocks in play, then ranks them by relative volume: opening-range relative volume (the
volume of the first 5 minutes against the same window of up to SCAN_HISTORY_DAYS previous
sessions) where those bars are already stored, else the scanner's own relative volume; a
stock with neither keeps its scanner place after the others. The scan fetches no bars: the
live loop fetches today's bars and history only for the stocks accounts keep. An account
with the scan on takes the top N by rank of each market it scans (`account_stocks`); a day
account watches its stocks in its strategies' markets.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invstr.account_stocks import scan_symbols, stocks_for
from invstr.calendar import exchange_open, session_open_ts
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    IntradaySource,
    MinuteBar,
    ScanHit,
    fetch_with_fallback,
)
from invstr.day.events import log
from invstr.day.limits import day_bounds
from invstr.day.rules import DayStrategyDef
from invstr.models import (
    Account,
    AccountStrategy,
    DayOrder,
    DayScan,
    IntradayBar,
    Position,
    Strategy,
    Symbol,
)

MARKET_CURRENCY = {"US": "USD", "CA": "CAD"}
MARKET_LABEL = {"US": "US", "CA": "TSX"}
SOURCE_LABEL = {"ibkr": "IBKR", "yahoo": "Yahoo"}
SCAN_LIMIT = 50
OR_MINUTES = 5
SCAN_HISTORY_DAYS = 5
MINUTE = timedelta(minutes=1)
UNAVAILABLE_TAIL = "); accounts use their watchlists only"
SIDES = ("UP", "DOWN")
LOSERS_TAIL = "); short strategies use their watchlists only"


def losers_unavailable_text(market: str, err: str) -> str:
    return f"Morning scan for {MARKET_LABEL[market]} losers unavailable ({err}{LOSERS_TAIL}"


def unavailable_prefix(market: str) -> str:
    """The start of the DATA event text logged when no source can scan `market`."""
    return f"Morning scan for {MARKET_LABEL[market]} stocks unavailable ("


def unavailable_text(market: str, err: str) -> str:
    return f"{unavailable_prefix(market)}{err}{UNAVAILABLE_TAIL}"


def definition(st: Strategy) -> DayStrategyDef:
    return DayStrategyDef.model_validate(st.definition)


def day_strategies(s: Session, account_id: int | None = None) -> list[Strategy]:
    """Active, unarchived DAY strategies assigned to `account_id`, or to any DAY account."""
    assigned = select(AccountStrategy.strategy_id).join(
        Account, Account.id == AccountStrategy.account_id)
    assigned = (assigned.where(Account.kind == "DAY") if account_id is None
                else assigned.where(Account.id == account_id))
    return list(s.scalars(select(Strategy).where(
        Strategy.id.in_(assigned), Strategy.kind == "DAY", Strategy.active.is_(True),
        Strategy.archived.is_(False)).order_by(Strategy.id)))


def scanning_accounts(s: Session) -> list[Account]:
    """Live (non-REPLAY) accounts with the morning scan on that are in use: at least one
    active, unarchived strategy of the account's kind is assigned to it."""
    in_use = (select(AccountStrategy.account_id)
              .join(Strategy, Strategy.id == AccountStrategy.strategy_id)
              .join(Account, Account.id == AccountStrategy.account_id)
              .where(Strategy.kind == Account.kind, Strategy.active.is_(True),
                     Strategy.archived.is_(False)))
    return list(s.scalars(select(Account).where(
        Account.kind.in_(("INVESTING", "DAY")), Account.scan_on.is_(True),
        Account.id.in_(in_use)).order_by(Account.id)))


def day_stocks(s: Session, account_id: int, day: date, direction: str | None = None) -> set[int]:
    """The stocks a day account's strategies of `direction` may buy (LONG) or short (SHORT) on
    `day`: its stocks for that direction (`stocks_for`: the scan's gainers or losers) in the
    markets of its active DAY strategies of that direction. None: the union over the
    directions of its active strategies."""
    markets: dict[str, set[str]] = {}
    for st in day_strategies(s, account_id):
        defn = definition(st)
        if direction is None or defn.direction == direction:
            markets.setdefault(defn.direction, set()).update(defn.markets)
    acc = s.get(Account, account_id)
    out: set[int] = set()
    for dirn, mkts in markets.items():
        ids = stocks_for(s, acc, day, dirn)
        if ids:
            out |= set(s.scalars(select(Symbol.id).where(
                Symbol.id.in_(ids), Symbol.currency.in_({MARKET_CURRENCY[m] for m in mkts}))))
    return out


def watch_list(s: Session, account_id: int, day: date) -> list[int]:
    """Symbol ids the account watches on `day`: its stocks in its strategies' markets
    (`day_stocks`), plus its OPEN positions and PENDING day orders."""
    return sorted(day_stocks(s, account_id, day) | held_symbols(s, account_id))


def held_symbols(s: Session, account_id: int) -> set[int]:
    """Symbol ids of the account's OPEN positions and PENDING day orders."""
    ids = set(s.scalars(select(Position.symbol_id).where(
        Position.account_id == account_id, Position.status == "OPEN")))
    ids |= set(s.scalars(select(DayOrder.symbol_id).where(
        DayOrder.account_id == account_id, DayOrder.status == "PENDING")))
    return ids


def symbol_ref(sym: Symbol) -> SymbolRef:
    return SymbolRef(sym.ticker, sym.currency, sym.exchange, sym.con_id)


def previous_sessions(currency: str, day: date, n: int) -> list[date]:
    """The market's last `n` session days before `day`, most recent first."""
    out: list[date] = []
    d = day
    for _ in range(n * 3 + 15):
        if len(out) == n:
            break
        d -= timedelta(days=1)
        if exchange_open(currency, d):
            out.append(d)
    return out


def stored_days(s: Session, symbol_id: int | None, days: list[date]) -> set[date]:
    """The days among `days` with at least one stored intraday bar of the symbol."""
    if symbol_id is None:
        return set()
    out = set()
    for d in days:
        start, end = day_bounds(d)
        if s.scalar(select(IntradayBar.ts).where(
                IntradayBar.symbol_id == symbol_id, IntradayBar.ts >= start,
                IntradayBar.ts < end).limit(1)) is not None:
            out.add(d)
    return out


def fetch_days(sources: list[IntradaySource], ref: SymbolRef, days: list[date]
               ) -> list[tuple[list[MinuteBar], str]]:
    """Each day's bars from the first source that has them; days no source serves are
    skipped quietly (Yahoo keeps only about 7 days of 1-minute bars)."""
    out = []
    for d in days:
        try:
            out.append(fetch_with_fallback(sources, ref, d))
        except SourceUnavailable:
            continue
    return out


def _scan_market(sources: list[IntradaySource], market: str, side: str = "UP"
                 ) -> tuple[list[ScanHit], str] | str:
    """(hits, source name) from the first source with results, else the errors' text."""
    errors = []
    for src in sources:
        try:
            hits = src.scan(market, limit=SCAN_LIMIT, side=side)
        except SourceUnavailable as e:
            errors.append(str(e))
            continue
        if hits:
            return hits, src.name
        errors.append(f"{src.name}: no results")
    return "; ".join(errors) or "no intraday sources"


def _window_volume(bars: list[MinuteBar], open_ts: datetime) -> float | None:
    """Volume of the first OR_MINUTES bars from `open_ts`; None when the range isn't complete."""
    end = open_ts + OR_MINUTES * MINUTE
    inside = [b for b in bars if open_ts <= b.ts < end]
    if not inside or max(b.ts for b in bars) < end - MINUTE:
        return None
    return float(sum(b.volume for b in inside))


def _stored_bars(s: Session, symbol_id: int, day: date) -> list[MinuteBar]:
    start, end = day_bounds(day)
    return [MinuteBar(r.ts, r.open, r.high, r.low, r.close, r.volume)
            for r in s.scalars(select(IntradayBar).where(
                IntradayBar.symbol_id == symbol_id, IntradayBar.ts >= start,
                IntradayBar.ts < end).order_by(IntradayBar.ts))]


def _relative_volume(today: list[MinuteBar], history: dict[date, list[MinuteBar]],
                     currency: str, day: date) -> float | None:
    now = _window_volume(today, session_open_ts(currency, day))
    if now is None:
        return None
    past = [v for d, bars in history.items()
            if (v := _window_volume(bars, session_open_ts(currency, d))) is not None]
    if not past or sum(past) <= 0:
        return None
    return round(now / (sum(past) / len(past)), 2)


def needed_markets(s: Session, day: date) -> list[str]:
    """Markets open on `day` that an account with the scan on (`scanning_accounts`, investing
    or day) scans."""
    wanted = {m for acc in scanning_accounts(s) for m in acc.scan_markets}
    return [m for m in ("US", "CA") if m in wanted and exchange_open(MARKET_CURRENCY[m], day)]


def _stored_relative_volume(s: Session, symbol_id: int | None, currency: str, day: date,
                            at: datetime) -> float | None:
    if symbol_id is None:
        return None
    today = [b for b in _stored_bars(s, symbol_id, day) if b.ts + MINUTE <= at]
    if not today:
        return None
    prev = previous_sessions(currency, day, SCAN_HISTORY_DAYS)
    history = {d: _stored_bars(s, symbol_id, d) for d in stored_days(s, symbol_id, prev)}
    return _relative_volume(today, history, currency, day)


def run_scan(s: Session, sources: list[IntradaySource], *, day: date, at: datetime,
             markets: list[str] | None = None) -> list[DayScan]:
    """Scan each needed market (`needed_markets`, or those of `markets` among them); save
    the ranked rows (replacing that day's rows for the market) and log one SCAN event, or a
    DATA event per market no source can scan. `at` is naive UTC. The scanner calls happen
    before any write; only flushes."""
    needed = needed_markets(s, day)
    markets = needed if markets is None else [m for m in needed if m in markets]
    scanned: dict[tuple[str, str], tuple[list[ScanHit], str]] = {}
    failed: dict[str, str] = {}
    failed_down: dict[str, str] = {}
    for m in markets:
        for side in SIDES:
            if side == "DOWN" and m in failed:
                continue  # no source could scan the market's gainers: don't try again for losers
            got = _scan_market(sources, m, side)
            if not isinstance(got, str):
                scanned[m, side] = got
            elif side == "UP":
                failed[m] = got
            else:
                failed_down[m] = got

    rows: list[DayScan] = []
    for (m, side), (hits, source) in scanned.items():
        s.execute(delete(DayScan).where(DayScan.date == day, DayScan.market == m,
                                        DayScan.side == side))
        ranked = []
        for order, h in enumerate(hits):
            known = s.scalar(select(Symbol.id).where(Symbol.ticker == h.ticker,
                                                     Symbol.currency == h.currency))
            rel = _stored_relative_volume(s, known, h.currency, day, at)
            if rel is None:
                rel = h.rel_volume
            ranked.append((rel is None, -(rel or 0.0), order, _symbol_for(s, h), h, rel))
        ranked.sort(key=lambda r: r[:3])
        for rank, (_, _, _, sym, h, rel) in enumerate(ranked, start=1):
            row = DayScan(date=day, market=m, symbol_id=sym.id, rank=rank, side=side, gap_pct=h.gap_pct,
                          rel_volume=rel, source=source, reason=h.reason)
            s.add(row)
            rows.append(row)
    s.flush()

    for m, err in failed.items():
        log(s, at=at, kind="DATA", text=unavailable_text(m, err))
    for m, err in failed_down.items():
        log(s, at=at, kind="DATA", text=losers_unavailable_text(m, err))
    if scanned:
        accounts = scanning_accounts(s)
        picked = {side: set().union(*(scan_symbols(s, acc, day, side) for acc in accounts))
                  for side in SIDES}
        markets_of = {(r.symbol_id, r.side): r.market for r in rows}

        def count(m: str, side: str) -> int:
            return sum(markets_of.get((i, side)) == m for i in picked[side])

        parts = []
        for m in dict.fromkeys(m for m, _ in scanned):
            parts.append(f"{MARKET_LABEL[m]} {count(m, 'UP')} up, {count(m, 'DOWN')} down"
                         if (m, "DOWN") in scanned else f"{MARKET_LABEL[m]} {count(m, 'UP')}")
        names = " and ".join(dict.fromkeys(SOURCE_LABEL.get(src, src)
                                           for _, src in scanned.values()))
        log(s, at=at, kind="SCAN",
            text=f"Morning scan: {len(picked['UP'] | picked['DOWN'])} stocks in play "
                 f"({', '.join(parts)}), from {names}")
    return rows


def _symbol_for(s: Session, h: ScanHit) -> Symbol:
    sym = s.scalar(select(Symbol).where(Symbol.ticker == h.ticker, Symbol.currency == h.currency))
    if sym is None:
        sym = Symbol(ticker=h.ticker, currency=h.currency, exchange=h.exchange, name=h.name)
        s.add(sym)
        s.flush()
    elif not sym.name and h.name:
        sym.name = h.name
    return sym


def scan_rows(s: Session, day: date) -> list[dict]:
    """The day's scan picks, by market (US first), side (UP first) and rank."""
    return [{"market": r.market, "side": r.side, "rank": r.rank, "symbol_id": r.symbol_id, "ticker": ticker,
             "gap_pct": r.gap_pct, "rel_volume": r.rel_volume, "source": r.source,
             "reason": r.reason}
            for r, ticker in s.execute(
                select(DayScan, Symbol.ticker).join(Symbol, Symbol.id == DayScan.symbol_id)
                .where(DayScan.date == day).order_by(DayScan.market.desc(), DayScan.side.desc(), DayScan.rank))]
