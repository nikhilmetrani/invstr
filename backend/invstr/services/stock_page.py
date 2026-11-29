"""Stock page data: price bars (adjusted), trade marks and key numbers.

Daily bars are adjusted: the factor `adj_close / close` is applied to open/high/low and the close
is the adjusted close. `1D` is today's minute bars: the stored `intraday_bars` when there are
any (regular session only), else an on-demand Yahoo fetch that includes pre-market and
after-hours (its own fetch path: the day-trading engine's fetcher stays regular-hours only),
cached 60 s and never stored."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr import indicators
from invstr.accounts import account_strategy_ids
from invstr.api.schemas import open_position_views
from invstr.calendar import TORONTO, session_open_ts
from invstr.data.types import SymbolRef
from invstr.day.data import MinuteBar, in_regular_hours, local_date
from invstr.day.limits import day_bounds
from invstr.direction import (
    CLOSE_SIDE,
    CLOSING_SIDES,
    DIRECTION_OF,
    LONG,
    OPEN_SIDE,
    OPENING_SIDES,
    SHORT,
    sign,
)
from invstr.engine.signals import buy_checks, fundable_flags, visible_signals
from invstr.models import (
    Account,
    Bar,
    DayReplay,
    DayScan,
    HoldingPlan,
    IntradayBar,
    OutsideCache,
    PlanStep,
    Position,
    Run,
    Strategy,
    Symbol,
    Trade,
    Watchlist,
    WatchlistItem,
)
from invstr.money import cash, px, qty_str
from invstr.paper.plans import plan_figures
from invstr.replays.common import _last_day, _open_mark
from invstr.services import research
from invstr.services.quotes import quote

RANGES: dict[str, int | None] = {"1W": 7, "1M": 31, "3M": 92, "1Y": 366, "5Y": 1827, "ALL": None}
MINUTE_TTL = 60.0
MINUTE_DEADLINE = 4.0  # seconds; on the request path

MinuteFetcher = Callable[[Symbol, date], list[MinuteBar]]


def _finite(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _yahoo_minutes(sym: Symbol, day: date) -> list[MinuteBar]:
    """All of `day`'s 1-minute bars including pre-market and after-hours (naive UTC)."""
    import yfinance as yf

    from invstr.data.yahoo import yahoo_symbol

    ref = SymbolRef(sym.ticker, sym.currency, sym.exchange, sym.con_id)
    df = yf.Ticker(yahoo_symbol(ref)).history(
        start=(day - timedelta(days=1)).isoformat(), end=(day + timedelta(days=2)).isoformat(),
        interval="1m", auto_adjust=False, actions=False, prepost=True)
    out: list[MinuteBar] = []
    if df is None or len(df) == 0:
        return out
    for idx, row in df.iterrows():
        ts = idx.tz_convert("UTC").tz_localize(None) if idx.tzinfo else idx
        ts = ts.to_pydatetime().replace(second=0, microsecond=0)
        vals = [_finite(row.get(c)) for c in ("Open", "High", "Low", "Close")]
        if any(v is None for v in vals) or local_date(ts) != day:
            continue
        out.append(MinuteBar(ts, *vals, int(_finite(row.get("Volume")) or 0)))
    return out


_fetcher: MinuteFetcher = _yahoo_minutes
_lock = threading.Lock()
_cache: dict[tuple[int, date], tuple[float, list[MinuteBar]]] = {}
_clock: Callable[[], float] = time.monotonic


def set_minute_fetcher(fn: MinuteFetcher | None) -> None:
    """Replace the 1D fetcher (tests); None restores Yahoo. Clears the cache."""
    global _fetcher
    _fetcher = fn or _yahoo_minutes
    with _lock:
        _cache.clear()


def _fetch_minutes(sym: Symbol, day: date) -> list[MinuteBar]:
    from invstr.services.outside import _run_with_deadline

    key = (sym.id, day)
    with _lock:
        hit = _cache.get(key)
    if hit is not None and _clock() - hit[0] < MINUTE_TTL:
        return hit[1]
    try:
        bars = _run_with_deadline(lambda x: _fetcher(x, day), sym, MINUTE_DEADLINE)
    except Exception:  # noqa: BLE001 -- any failure means no 1D
        bars = []
    with _lock:
        for k in [k for k in _cache if k[1] != day]:
            del _cache[k]
        _cache[key] = (_clock(), bars)
    return bars


def _peek_minutes(sym: Symbol, day: date) -> bool:
    """Whether a fresh cache entry holds minute rows for the day (never fetches)."""
    with _lock:
        hit = _cache.get((sym.id, day))
    return hit is not None and _clock() - hit[0] < MINUTE_TTL and bool(hit[1])


def _maybe_1d(s: Session, sym: Symbol, day: date, now: datetime) -> bool:
    """Whether to offer 1D without fetching: stored minutes, a fresh cached fetch, or
    optimistically a session day between 04:00 and 20:00 ET."""
    lo, hi = day_bounds(day)
    if s.scalar(select(IntradayBar.symbol_id).where(
            IntradayBar.symbol_id == sym.id, IntradayBar.ts >= lo, IntradayBar.ts < hi).limit(1)) \
            is not None or _peek_minutes(sym, day):
        return True
    if session_open_ts(sym.currency, day) is None:
        return False
    return 4 <= now.astimezone(ZoneInfo("America/New_York")).hour < 20


def _session(ts: datetime) -> str:
    if in_regular_hours(ts):
        return "REGULAR"
    local = ts.replace(tzinfo=UTC).astimezone(TORONTO)
    return "PRE" if local.hour < 12 else "POST"


def _minute_rows(s: Session, sym: Symbol, day: date) -> list[dict]:
    lo, hi = day_bounds(day)
    stored = s.execute(select(IntradayBar).where(
        IntradayBar.symbol_id == sym.id, IntradayBar.ts >= lo, IntradayBar.ts < hi)
        .order_by(IntradayBar.ts)).scalars().all()
    if stored:
        bars = [MinuteBar(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in stored]
    elif session_open_ts(sym.currency, day) is not None:
        bars = sorted(_fetch_minutes(sym, day), key=lambda b: b.ts)
    else:
        bars = []
    return [{"t": b.ts.replace(tzinfo=UTC).isoformat(), "open": str(px(b.open)),
             "high": str(px(b.high)), "low": str(px(b.low)), "close": str(px(b.close)),
             "volume": int(b.volume), "session": _session(b.ts)} for b in bars]


def _daily(s: Session, symbol_id: int, upto: date | None = None) -> list[Bar]:
    q = select(Bar).where(Bar.symbol_id == symbol_id).order_by(Bar.date)
    if upto is not None:
        q = q.where(Bar.date <= upto)
    return list(s.execute(q).scalars())


def _adj(b: Bar) -> tuple[float, float, float, float]:
    f = b.adj_close / b.close if b.close else 1.0
    return b.open * f, b.high * f, b.low * f, b.adj_close


def _label(t: Trade, ccy: str, account: str) -> str:
    prefix = "US$" if ccy == "USD" else "C$"
    shares = format(t.shares.normalize(), "f")
    verb = t.side.capitalize()  # Buy, Sell, Short, Cover
    return f"{verb} {shares} sh at {prefix}{cash(t.price)} · {account}"


def _marks(s: Session, sym: Symbol, start: date, end: date) -> list[dict]:
    rows = s.execute(
        select(Trade, Account.name).join(Position, Trade.position_id == Position.id)
        .join(Account, Position.account_id == Account.id)
        .where(Position.symbol_id == sym.id, Account.kind != "REPLAY",
               Trade.fill_date >= start, Trade.fill_date <= end)
        .order_by(Trade.fill_date, Trade.id)).all()
    return [{"t": (t.filled_at.replace(tzinfo=UTC).isoformat() if t.filled_at and start == end
                   else t.fill_date.isoformat()),
             "kind": "up" if t.side in ("BUY", "COVER") else "down",
             "label": _label(t, sym.currency, name)}
            for t, name in rows]


def bars_for(s: Session, symbol_id: int, range_: str, now: datetime) -> dict:
    if range_ != "1D" and range_ not in RANGES:
        raise ValueError(f"range must be one of 1D, {', '.join(RANGES)}")
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError("unknown stock")
    today = now.astimezone(TORONTO).date()
    daily = _daily(s, symbol_id, today)
    latest = daily[-1].date if daily else None
    available: list[str] = []
    minutes = _minute_rows(s, sym, today) if range_ == "1D" else []
    if minutes if range_ == "1D" else _maybe_1d(s, sym, today, now):
        available.append("1D")
    if daily:
        for name, days in RANGES.items():
            if days is None:
                if len(daily) >= 2:
                    available.append(name)
            elif daily[0].date <= latest - timedelta(days=days):
                available.append(name)
    if range_ == "1D":
        return {"range": range_, "bars": minutes, "marks": _marks(s, sym, today, today),
                "available": available}
    days = RANGES[range_]
    start = daily[0].date if days is None and daily else (
        latest - timedelta(days=days) if daily else today)
    out = []
    for b in daily:
        if b.date < start:
            continue
        o, h, lo, c = _adj(b)
        out.append({"t": b.date.isoformat(), "open": str(px(o)), "high": str(px(h)),
                    "low": str(px(lo)), "close": str(px(c)), "volume": int(b.volume)})
    return {"range": range_, "bars": out, "marks": _marks(s, sym, start, today),
            "available": available}


def _last(series: pd.Series) -> float | None:
    v = series.iloc[-1] if len(series) else float("nan")
    return None if math.isnan(v) else float(v)


def _str(v: float | None) -> str | None:
    return None if v is None else str(px(v))


def key_numbers(s: Session, symbol_id: int, today: date) -> dict:
    daily = _daily(s, symbol_id, today)
    keys = ("open", "prev_close", "day_low", "day_high", "low_52w", "high_52w", "pos_52w",
            "volume", "avg_volume_20", "volume_ratio", "sma50", "sma200", "rsi14",
            "volatility20", "above_sma50", "above_sma200")
    out: dict = dict.fromkeys(keys)
    if not daily:
        return out
    last = daily[-1]
    out.update(open=_str(last.open), day_low=_str(last.low), day_high=_str(last.high),
               volume=int(last.volume),
               prev_close=_str(daily[-2].close) if len(daily) > 1 else None)
    adj = pd.Series([b.adj_close for b in daily], dtype=float)
    price = float(adj.iloc[-1])
    if daily[0].date <= last.date - timedelta(days=365):
        year = [_adj(b) for b in daily if b.date > last.date - timedelta(days=365)]
        lo, hi = min(a[2] for a in year), max(a[1] for a in year)
        out.update(low_52w=_str(lo), high_52w=_str(hi))
        out["pos_52w"] = round(min(1.0, max(0.0, (price - lo) / (hi - lo))), 4) if hi > lo else None
    if len(daily) >= 20:
        avg = sum(b.volume for b in daily[-20:]) / 20
        out["avg_volume_20"] = round(avg)
        out["volume_ratio"] = round(last.volume / avg, 2) if avg else None
    for n in (50, 200):
        v = _last(indicators.sma(adj, n))
        out[f"sma{n}"] = _str(v)
        out[f"above_sma{n}"] = None if v is None else price > v
    r = _last(indicators.rsi(adj, 14))
    out["rsi14"] = None if r is None else round(r, 2)
    v = _last(indicators.volatility(adj, 20))
    out["volatility20"] = None if v is None else round(v, 2)
    return out


# --- summary and history ---------------------------------------------------------------

def _symbol_json(sym: Symbol) -> dict:
    from invstr.data.yahoo import yahoo_symbol

    ref = SymbolRef(sym.ticker, sym.currency, sym.exchange, sym.con_id)
    return {"id": sym.id, "ticker": sym.ticker, "name": sym.name or "", "exchange": sym.exchange or "",
            "currency": sym.currency, "yahoo": yahoo_symbol(ref),
            "slug": yahoo_symbol(ref)}


def _cached(s: Session, symbol_id: int, part: str):
    row = s.get(OutsideCache, (symbol_id, part))
    return row.payload if row is not None and row.ok else None


def _hint_earnings(s: Session, symbol_id: int, today: date) -> int | None:
    data = _cached(s, symbol_id, "company")
    iso = data.get("next_earnings") if isinstance(data, dict) else None
    try:
        days = (date.fromisoformat(iso) - today).days if iso else None
    except ValueError:
        return None
    return days if days is not None and days >= 0 else None


def _hint_news(s: Session, symbol_id: int, now: datetime) -> int | None:
    items = _cached(s, symbol_id, "news")
    if not isinstance(items, list):
        return None
    cutoff = now.astimezone(UTC) - timedelta(hours=24)
    n = 0
    for it in items:
        try:
            when = datetime.fromisoformat(str(it.get("published_at")))
        except (ValueError, AttributeError):
            continue
        if when >= cutoff:
            n += 1
    return n


def _plan_summary(s: Session, account_id: int, symbol_id: int, today: date) -> dict | None:
    plan = s.scalar(select(HoldingPlan).where(HoldingPlan.account_id == account_id,
                                              HoldingPlan.symbol_id == symbol_id))
    if plan is None:
        return None
    figs = plan_figures(s, plan, today)
    step = s.scalar(select(PlanStep).where(
        PlanStep.plan_id == plan.id, PlanStep.status.in_(("WAITING", "READY", "ORDERED")))
        .order_by(PlanStep.position, PlanStep.id).limit(1))
    return {"id": plan.id, "max_value_cad": plan.max_value_cad, "room_cad": figs.room_cad,
            "exit_price": plan.exit_price,
            "next_step": None if step is None else {
                "id": step.id, "status": step.status, "amount_kind": step.amount_kind,
                "amount": step.amount, "trigger": step.trigger}}


def stock_summary(s: Session, symbol_id: int, account_id: int, now: datetime,
                  today: date, *, all_strategies: bool = False) -> dict:
    """Everything the stock page's header and For you tab need for one account. Raises
    LookupError for an unknown stock or account (REPLAY accounts count as unknown)."""
    sym = s.get(Symbol, symbol_id)
    acc = s.get(Account, account_id)
    if sym is None or acc is None or acc.kind == "REPLAY":
        raise LookupError("not found")

    member = set(s.scalars(select(WatchlistItem.watchlist_id).where(
        WatchlistItem.symbol_id == symbol_id)))
    watchlists = [{"id": w.id, "name": w.name, "member": w.id in member}
                  for w in s.scalars(select(Watchlist).order_by(Watchlist.name))]
    scan_markets = list(s.scalars(
        select(DayScan.market).where(DayScan.date == today, DayScan.symbol_id == symbol_id,
                                     DayScan.rank <= acc.scan_top_n)
        .order_by(DayScan.market).distinct())) if acc.scan_on else []

    views = [v for v in open_position_views(s, today, account_id=account_id)
             if v["symbol_id"] == symbol_id]
    held_elsewhere = []
    for other in s.scalars(select(Account).where(Account.id != account_id,
                                                 Account.kind != "REPLAY").order_by(Account.id)):
        total = sum((p.shares for p in s.scalars(select(Position).where(
            Position.account_id == other.id, Position.symbol_id == symbol_id,
            Position.status == "OPEN"))), Decimal(0))
        if total > 0:
            held_elsewhere.append({"account_id": other.id, "account_name": other.name,
                                   "shares": qty_str(total)})

    # signals of the latest OK run that this account can act on
    run_date = s.scalar(select(func.max(Run.market_date)).where(Run.status == "OK"))
    visible = visible_signals(s, account_id=account_id, today=today)
    flags = fundable_flags(s, visible, today, account_id=account_id)  # as the dashboard does
    by_sig = {v.signal.id: v for v in flags}
    sigs = [x for x in visible if run_date is not None and x.run_date == run_date
            and x.symbol_id == symbol_id and x.replay_id is None]
    sig_of: dict[int, dict] = {}
    for x in sorted(sigs, key=lambda y: y.side != "BUY"):  # a BUY wins over a SELL
        v = by_sig.get(x.id)
        sig_of.setdefault(x.strategy_id, {
            "side": x.side, "indicator_value": x.indicator_value,
            "fundable": None if v is None else v.fundable,
            "unfundable_reason": None if v is None else v.unfundable_reason})

    assigned = account_strategy_ids(s, account_id)
    active = list(s.scalars(select(Strategy).where(Strategy.active.is_(True),
                                                   Strategy.kind == acc.kind)
                            .order_by(Strategy.id)))
    chosen = [st for st in active if st.id in assigned or all_strategies]
    checks = {c["strategy_id"]: c for c in buy_checks(s, symbol_id, [st.id for st in chosen], today)}
    strategies = [{"strategy_id": st.id, "strategy": st.name, "assigned": st.id in assigned,
                   "signal": sig_of.get(st.id) if st.id in assigned else None,
                   "check": checks[st.id]} for st in chosen if st.id in checks]

    note = research.latest_for(s, [symbol_id]).get(symbol_id)
    kinds = {x["side"] for x in sig_of.values()}
    hints = {"signal": "BUY" if "BUY" in kinds else "SELL" if "SELL" in kinds else None,
             "held": bool(views),
             "stance": note.get("stance") if note else None,
             "earnings_in_days": _hint_earnings(s, symbol_id, today),
             "news_24h": _hint_news(s, symbol_id, now)}
    return {"symbol": _symbol_json(sym), "quote": quote(s, symbol_id, now, extended=True),
            "key_numbers": key_numbers(s, symbol_id, today), "watchlists": watchlists,
            "scan_markets": scan_markets, "account": {"id": acc.id, "kind": acc.kind},
            "positions": views, "held_elsewhere": held_elsewhere,
            "plan": _plan_summary(s, account_id, symbol_id, today),
            "strategies": strategies, "hints": hints}


def history(s: Session, symbol_id: int) -> dict:
    """The stock's ledger rows across every non-REPLAY account (newest first, at most 100:
    buys, sells and imported holdings; `at` is always a date, YYYY-MM-DD) and one summary per replay whose trades include it."""
    rows: list[tuple[str, int, dict]] = []
    q = (select(Trade, Account).join(Position, Trade.position_id == Position.id)
         .join(Account, Account.id == Position.account_id)
         .where(Position.symbol_id == symbol_id, Account.kind != "REPLAY"))
    for t, acc in s.execute(q):
        at = t.fill_date.isoformat()
        rows.append((t.fill_date.isoformat() + (t.filled_at.isoformat() if t.filled_at else ""),
                     t.id, {"at": at, "account_id": acc.id, "account_name": acc.name,
                            "kind": t.side, "shares": t.shares, "price": t.price,
                            "amount": cash(t.shares * t.price), "currency": t.currency}))
    sym = s.get(Symbol, symbol_id)
    q = (select(Position, Account).join(Account, Account.id == Position.account_id)
         .where(Position.symbol_id == symbol_id, Position.source == "IMPORT",
                Account.kind != "REPLAY"))
    for p, acc in s.execute(q):
        rows.append((p.opened_on.isoformat(), 10**9 + p.id,
                     {"at": p.opened_on.isoformat(), "account_id": acc.id,
                      "account_name": acc.name, "kind": "IMPORT", "shares": p.shares,
                      "price": p.avg_cost, "amount": cash(p.shares * p.avg_cost),
                      "currency": sym.currency}))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)

    return {"rows": [r[2] for r in rows[:100]], "replays": _replay_summaries(s, symbol_id)}


def _replay_summaries(s: Session, symbol_id: int) -> list[dict]:
    """Finished (DONE or STOPPED) replays that bought or shorted the stock, newest first, at
    most 20. `return_pct` is the stock's own return in that replay: per direction, the gain
    (long: sale proceeds + value still held at the replay's last close - cost of the buys;
    short: the mirror) over what the opening trades were worth x 100, 1 dp."""
    out: list[dict] = []
    reps = s.scalars(select(DayReplay).where(
        DayReplay.status.in_(("DONE", "STOPPED")),
        DayReplay.account_id.in_(select(Position.account_id).where(Position.symbol_id == symbol_id)))
        .order_by(DayReplay.id.desc()))
    for rep in reps:
        trades = [t for t in s.scalars(
            select(Trade).join(Position, Trade.position_id == Position.id)
            .where(Position.account_id == rep.account_id, Position.symbol_id == symbol_id)
            .order_by(Trade.id))]
        buys = [t for t in trades if t.side in OPENING_SIDES]
        if not buys:
            continue
        cost = sum((t.shares * t.price for t in buys), Decimal(0))
        held = {d: sum((t.shares for t in trades if t.side == OPEN_SIDE[d]), Decimal(0))
                - sum((t.shares for t in trades if t.side == CLOSE_SIDE[d]), Decimal(0))
                for d in (LONG, SHORT)}
        mark = Decimal(0)
        if any(n > 0 for n in held.values()):
            mark, _ = _open_mark(s, rep.kind == "DAY", symbol_id, _last_day(s, rep))
        gain = None
        if mark is not None:  # per direction: closing proceeds + value still held - opening cost
            gain = sum((sign(DIRECTION_OF[t.side]) * t.shares * t.price
                        * (1 if t.side in CLOSING_SIDES else -1) for t in trades), Decimal(0))
            gain += sum((sign(d) * max(n, Decimal(0)) * mark for d, n in held.items()), Decimal(0))
        pct = None
        if gain is not None and cost > 0:
            pct = (gain / cost * 100).quantize(Decimal("0.1"))
        st = s.get(Strategy, rep.strategy_id)
        out.append({"replay_id": rep.id, "name": st.name if st else f"Replay {rep.id}",
                    "months": rep.months, "trades": len(buys),
                    "return_pct": None if pct is None else str(pct)})
        if len(out) == 20:
            break
    return out
