"""The morning scan and what each day account watches (spec 3.3).

The scan asks the first intraday source that can (IBKR, then Yahoo) for each needed market's
stocks in play, then ranks them by opening-range relative volume: the volume of the first 5
minutes against the same window of up to SCAN_HISTORY_DAYS previous sessions (stored, or
fetched best effort and stored). A stock whose ratio can't be computed keeps its scanner
place after the ranked ones. A strategy with both markets takes its top N by rank, US first
on equal ranks.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invstr.calendar import exchange_open, session_close_ts, session_open_ts
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import (
    IntradaySource,
    MinuteBar,
    ScanHit,
    fetch_with_fallback,
    local_date,
    store_minutes,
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
    WatchlistItem,
)

MARKET_CURRENCY = {"US": "USD", "CA": "CAD"}
MARKET_LABEL = {"US": "US", "CA": "TSX"}
SOURCE_LABEL = {"ibkr": "IBKR", "yahoo": "Yahoo"}
SCAN_LIMIT = 50
OR_MINUTES = 5
SCAN_HISTORY_DAYS = 5
MINUTE = timedelta(minutes=1)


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


def watchlist_symbols(s: Session, st: Strategy) -> set[int]:
    """The strategy's watchlist stocks in its markets (no watchlist picked: none)."""
    if not st.watchlist_ids:
        return set()
    currencies = {MARKET_CURRENCY[m] for m in definition(st).markets}
    rows = s.execute(select(WatchlistItem.symbol_id, Symbol.currency)
                     .join(Symbol, Symbol.id == WatchlistItem.symbol_id)
                     .where(WatchlistItem.watchlist_id.in_(st.watchlist_ids)))
    return {sid for sid, ccy in rows if ccy in currencies}


def scan_picks(s: Session, day: date, strategies: list[Strategy] | None = None
               ) -> dict[int, list[int]]:
    """Strategy id -> its top N scanned symbol ids on `day`, for strategies using the scan."""
    rows = list(s.scalars(select(DayScan).where(DayScan.date == day)))
    out: dict[int, list[int]] = {}
    for st in day_strategies(s) if strategies is None else strategies:
        d = definition(st)
        if not d.use_scan:
            continue
        mine = sorted((r for r in rows if r.market in d.markets),
                      key=lambda r: (r.rank, d.markets.index(r.market)))
        out[st.id] = [r.symbol_id for r in mine][:d.top_n]
    return out


def watch_list(s: Session, account_id: int, day: date) -> list[int]:
    """Symbol ids the account watches on `day`: each assigned active DAY strategy's scan top N
    and watchlists, plus its OPEN positions and PENDING day orders."""
    strategies = day_strategies(s, account_id)
    picks = scan_picks(s, day, strategies)
    ids: set[int] = set()
    for st in strategies:
        ids |= set(picks.get(st.id, [])) | watchlist_symbols(s, st)
    ids |= set(s.scalars(select(Position.symbol_id).where(
        Position.account_id == account_id, Position.status == "OPEN")))
    ids |= set(s.scalars(select(DayOrder.symbol_id).where(
        DayOrder.account_id == account_id, DayOrder.status == "PENDING")))
    return sorted(ids)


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


def _scan_market(sources: list[IntradaySource], market: str
                 ) -> tuple[list[ScanHit], str] | str:
    """(hits, source name) from the first source with results, else the errors' text."""
    errors = []
    for src in sources:
        try:
            hits = src.scan(market, limit=SCAN_LIMIT)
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


def run_scan(s: Session, sources: list[IntradaySource], *, day: date, at: datetime
             ) -> list[DayScan]:
    """Scan each market open on `day` that an active assigned DAY strategy with use_scan
    needs; save the ranked rows (replacing that day's rows for the market) and log one SCAN
    event, or a DATA event per market no source can scan. `at` is naive UTC; only bars
    completed by then are used. Network first, then the writes; only flushes."""
    strategies = [st for st in day_strategies(s) if definition(st).use_scan]
    markets = [m for m in ("US", "CA")
               if any(m in definition(st).markets for st in strategies)
               and exchange_open(MARKET_CURRENCY[m], day)]
    scanned: dict[str, tuple[list[ScanHit], str]] = {}
    failed: dict[str, str] = {}
    for m in markets:
        got = _scan_market(sources, m)
        if isinstance(got, str):
            failed[m] = got
        else:
            scanned[m] = got

    # Bars for ranking: today's opening range and previous sessions (stored or fetched).
    fetched: dict[tuple[str, str], tuple[list[MinuteBar], str, dict[date, list[MinuteBar]],
                                         list[tuple[list[MinuteBar], str]]]] = {}
    for m, (hits, _) in scanned.items():
        for h in hits:
            ref = SymbolRef(h.ticker, h.currency, h.exchange)
            known = s.scalar(select(Symbol.id).where(Symbol.ticker == h.ticker,
                                                     Symbol.currency == h.currency))
            close = session_close_ts(h.currency, day)
            try:
                bars, src = fetch_with_fallback(sources, ref, day)
                bars = [b for b in bars if b.ts + MINUTE <= at and b.ts < close]
            except SourceUnavailable:
                bars, src = [], ""
            prev = previous_sessions(h.currency, day, SCAN_HISTORY_DAYS)
            have = stored_days(s, known, prev)
            history = {d: _stored_bars(s, known, d) for d in have}
            new_days = fetch_days(sources, ref, [d for d in prev if d not in have])
            for got, _ in new_days:
                if got:
                    history[local_date(got[0].ts)] = got
            fetched[(h.ticker, h.currency)] = (bars, src, history, new_days)

    rows: list[DayScan] = []
    for m, (hits, source) in scanned.items():
        s.execute(delete(DayScan).where(DayScan.date == day, DayScan.market == m))
        ranked = []
        for order, h in enumerate(hits):
            sym = _symbol_for(s, h)
            bars, src, history, new_days = fetched[(h.ticker, h.currency)]
            if bars:
                store_minutes(s, sym.id, bars, src)
            for got, got_src in new_days:
                store_minutes(s, sym.id, got, got_src)
            rel = _relative_volume(bars, history, h.currency, day)
            ranked.append((rel is None, -(rel or 0.0), order, sym, h, rel))
        ranked.sort(key=lambda r: r[:3])
        for rank, (_, _, _, sym, h, rel) in enumerate(ranked, start=1):
            row = DayScan(date=day, market=m, symbol_id=sym.id, rank=rank, gap_pct=h.gap_pct,
                          rel_volume=rel if rel is not None else h.rel_volume, source=source,
                          reason=h.reason)
            s.add(row)
            rows.append(row)
    s.flush()

    for m, err in failed.items():
        log(s, at=at, kind="DATA", text=f"Morning scan for {MARKET_LABEL[m]} stocks unavailable "
                                        f"({err}); strategies use their watchlists only")
    if scanned:
        picked = set().union(*scan_picks(s, day, strategies).values())
        markets_of = {r.symbol_id: r.market for r in rows}
        counts = ", ".join(f"{MARKET_LABEL[m]} {sum(markets_of.get(i) == m for i in picked)}"
                           for m in scanned)
        names = " and ".join(dict.fromkeys(SOURCE_LABEL.get(src, src)
                                           for _, src in scanned.values()))
        log(s, at=at, kind="SCAN",
            text=f"Morning scan: {len(picked)} stocks in play ({counts}), from {names}")
    return rows


def _symbol_for(s: Session, h: ScanHit) -> Symbol:
    sym = s.scalar(select(Symbol).where(Symbol.ticker == h.ticker, Symbol.currency == h.currency))
    if sym is None:
        sym = Symbol(ticker=h.ticker, currency=h.currency, exchange=h.exchange, name="")
        s.add(sym)
        s.flush()
    return sym
