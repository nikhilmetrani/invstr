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
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr import indicators
from invstr.calendar import TORONTO, session_open_ts
from invstr.data.types import SymbolRef
from invstr.day.data import MinuteBar, in_regular_hours, local_date
from invstr.day.limits import day_bounds
from invstr.models import Account, Bar, IntradayBar, Position, Symbol, Trade
from invstr.money import cash, px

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
    verb = "Buy" if t.side == "BUY" else "Sell"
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
             "kind": "up" if t.side == "BUY" else "down", "label": _label(t, sym.currency, name)}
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
