"""A day-trading account's value minute by minute through one session, for the 1D chart.

Nothing is stored for this: the value is rebuilt from what is (cash entries, trades with their
fill minute, stored 1-minute bars). Cash is the balance before the day plus the day's entries,
a trade's entries counted from its fill minute and other entries (deposits) from the open.
Each stock held (a short as negative shares) is valued at its latest 1-minute close so far (before its first bar of the
day, its last stored minute or daily close, else the trade price); USD at the day's rate.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.calendar import TORONTO, exchange_open, is_run_day, session_close_ts, session_open_ts
from invstr.data.store import last_close_on_or_before
from invstr.direction import CLOSING_SIDES, DIRECTION_OF, sign, signed_shares
from invstr.models import CashEntry, IntradayBar, Position, Symbol, Trade
from invstr.money import cash, qty_str
from invstr.paper.cash import balances
from invstr.paper.valuation import fx_on_or_before

MINUTE = timedelta(minutes=1)
_SEARCH_DAYS = 14


def _naive_utc(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(tzinfo=None)


def _bounds(d: date) -> tuple[datetime, datetime] | None:
    """The earliest open and latest close of the markets open on `d`, naive UTC."""
    opens = [session_open_ts(c, d) for c in ("USD", "CAD") if exchange_open(c, d)]
    closes = [session_close_ts(c, d) for c in ("USD", "CAD") if exchange_open(c, d)]
    opens, closes = [x for x in opens if x], [x for x in closes if x]
    return (min(opens), max(closes)) if opens and closes else None


def chart_day(now: datetime) -> date:
    """Today once a market has opened, else the latest earlier session day."""
    d = now.astimezone(TORONTO).date()
    b = _bounds(d) if is_run_day(d) else None
    if b is not None and _naive_utc(now) >= b[0]:
        return d
    for _ in range(_SEARCH_DAYS):
        d -= timedelta(days=1)
        if is_run_day(d) and _bounds(d) is not None:
            return d
    return d  # pragma: no cover


def _mark(t: Trade, sym: Symbol) -> dict:
    result = None
    if t.side in CLOSING_SIDES and t.avg_cost:
        result = sign(DIRECTION_OF[t.side]) * (t.price / t.avg_cost - 1) * 100
    return {"t": t.filled_at.isoformat() + "Z", "side": t.side, "ticker": sym.ticker,
            "shares": qty_str(t.shares), "price": t.price, "currency": t.currency,
            "result_pct": None if result is None else cash(result)}


def day_value_series(s: Session, account_id: int, now: datetime, day: date | None = None) -> dict:
    """{day, open, close, now, points: [{t, value_cad}], marks}: the account's value each
    minute from the open to now (to the close for a past day), and its fills as marks shaped
    like a replay's trade marks plus their minute `t`. Times are ISO UTC."""
    d = day or chart_day(now)
    b = _bounds(d)
    out = {"day": d, "open": None, "close": None, "now": None, "points": [], "marks": []}
    if b is None:
        return out
    open_ts, close_ts = b
    end = min(_naive_utc(now).replace(second=0, microsecond=0), close_ts - MINUTE)
    out.update(open=open_ts.isoformat() + "Z", close=close_ts.isoformat() + "Z")
    if end < open_ts:
        return out
    out["now"] = end.isoformat() + "Z"

    trades = list(s.execute(
        select(Trade, Position.symbol_id).join(Position, Position.id == Trade.position_id)
        .where(Position.account_id == account_id, Trade.fill_date <= d)
        .order_by(Trade.fill_date, Trade.filled_at, Trade.id)))

    def when(t: Trade) -> datetime:
        if t.fill_date < d:
            return datetime.min
        return t.filled_at or open_ts

    held: dict[int, Decimal] = defaultdict(Decimal)
    share_events: list[tuple[datetime, int, Decimal]] = []
    trade_at: dict[int, datetime] = {}
    for t, sid in trades:
        at = when(t)
        trade_at[t.id] = at
        delta = signed_shares(t.side, t.shares)  # a short is held as negative shares
        if at < open_ts:
            held[sid] += delta
        else:
            share_events.append((at, sid, delta))
    symbol_ids = {sid for _, sid in trades if held[sid] != 0} | {sid for _, sid, _ in share_events}
    syms = {x.id: x for x in s.scalars(select(Symbol).where(Symbol.id.in_(symbol_ids)))} \
        if symbol_ids else {}

    bal = balances(s, as_of=d - timedelta(days=1), account_id=account_id)
    cash_now = {c: Decimal(v) for c, v in bal.items()}
    cash_events: list[tuple[datetime, str, Decimal]] = []
    for e in s.scalars(select(CashEntry).where(CashEntry.account_id == account_id,
                                               CashEntry.date == d)):
        at = trade_at.get(e.trade_id, open_ts) if e.trade_id else open_ts
        if at <= open_ts:
            cash_now[e.currency] = cash_now.get(e.currency, Decimal(0)) + e.amount
        else:
            cash_events.append((at, e.currency, e.amount))

    fx = fx_on_or_before(s, d)
    rate = fx.rate if fx is not None else None

    # Prices: the latest 1-minute close so far, seeded with the last price before the open.
    price: dict[int, Decimal | None] = {}
    bars: dict[datetime, list[tuple[int, Decimal]]] = defaultdict(list)
    for sid in symbol_ids:
        prev = s.scalar(select(IntradayBar.close).where(
            IntradayBar.symbol_id == sid, IntradayBar.ts < open_ts)
            .order_by(IntradayBar.ts.desc()).limit(1))
        if prev is None:
            daily = last_close_on_or_before(s, sid, d - timedelta(days=1))
            prev = daily.close if daily is not None else None
        price[sid] = None if prev is None else Decimal(str(prev))
    if symbol_ids:
        for sid, ts, close in s.execute(select(IntradayBar.symbol_id, IntradayBar.ts, IntradayBar.close)
                                        .where(IntradayBar.symbol_id.in_(symbol_ids),
                                               IntradayBar.ts >= open_ts, IntradayBar.ts <= end)):
            bars[ts].append((sid, Decimal(str(close))))
    first_trade_price = {sid: t.price for t, sid in reversed(trades)}

    share_events.sort(key=lambda e: e[0])
    cash_events.sort(key=lambda e: e[0])
    si = ci = 0
    points = []
    ts = open_ts
    while ts <= end:
        while si < len(share_events) and share_events[si][0] <= ts:
            _, sid, delta = share_events[si]
            held[sid] += delta
            si += 1
        while ci < len(cash_events) and cash_events[ci][0] <= ts:
            _, ccy, amt = cash_events[ci]
            cash_now[ccy] = cash_now.get(ccy, Decimal(0)) + amt
            ci += 1
        for sid, close in bars.get(ts, ()):
            price[sid] = close
        usd = cash_now.get("USD", Decimal(0))
        cad = cash_now.get("CAD", Decimal(0))
        for sid, n in held.items():
            if n == 0:
                continue
            p = price.get(sid) or first_trade_price.get(sid)
            if p is None:
                continue
            if syms[sid].currency == "USD":
                usd += n * p
            else:
                cad += n * p
        if usd and rate is None:
            ts += MINUTE
            continue
        points.append({"t": ts.isoformat() + "Z", "value_cad": cash(cad + usd * (rate or 0))})
        ts += MINUTE
    out["points"] = points
    out["marks"] = [_mark(t, syms[sid]) for t, sid in trades
                    if t.fill_date == d and t.filled_at is not None and sid in syms]
    return out
