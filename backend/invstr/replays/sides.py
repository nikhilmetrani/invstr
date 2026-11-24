"""A replay's returns by currency side (spec 4): the CAD side (CAD cash and CAD stocks) in
C$, the USD side (USD cash and USD stocks) in US$, no exchange-rate effect.

A side's value on a snapshot day is its cash balance plus its stocks' shares held at the end
of that day times the stored close (`bars` for investment replays, `day_daily_bars` for day
replays), carrying the last close forward (a stock without a close yet is marked at its
trade price). Deposits, withdrawals and both legs of a currency conversion are flows, not
gains; FX fees are a cost. Gain = value - start value - flows since the first day; % = gain
over the start value plus the money moved in so far, a simple running basis (not
time-weighted like the combined line).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.models import Bar, CashEntry, DayDailyBar, DayReplay, Position, Symbol, Trade
from invstr.money import D, cash, px
from invstr.paper.metrics import pct
from invstr.replays import common

SIDES = ("CAD", "USD")
FLOWS = ("DEPOSIT", "WITHDRAWAL", "FX_CONVERT")


def side_lines(s: Session, rep: DayReplay) -> dict:
    """{"CAD": side, "USD": side} over the replay account's snapshot days; investment
    replays add buy-and-hold by side, day replays have None."""
    dates = [x.date for x in common.snapshots(s, rep.account_id)]
    entries = list(s.execute(
        select(CashEntry.date, CashEntry.currency, CashEntry.amount, CashEntry.kind)
        .where(CashEntry.account_id == rep.account_id).order_by(CashEntry.date, CashEntry.id)))
    trades = list(s.execute(
        select(Trade.fill_date, Trade.side, Trade.shares, Trade.price, Position.symbol_id,
               Symbol.currency)
        .join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == rep.account_id).order_by(Trade.fill_date, Trade.id)))
    closes = _closes(s, rep.kind, {t.symbol_id for t in trades},
                     min((t.fill_date for t in trades), default=None),
                     dates[-1] if dates else None)
    bh = _buy_and_hold_sides(s, rep, dates) if rep.kind != "DAY" else {}
    return {ccy: {**_side(ccy, dates, [e for e in entries if e.currency == ccy],
                          [t for t in trades if t.currency == ccy], closes),
                  "buy_and_hold": bh.get(ccy)}
            for ccy in SIDES}


def _closes(s: Session, kind: str, ids: set[int], since: date | None,
            until: date | None) -> list[tuple[date, int, Decimal]]:
    """(date, symbol id, close) of `ids` from `since` through `until`, by date."""
    if not ids or since is None or until is None:
        return []
    table = DayDailyBar if kind == "DAY" else Bar
    rows = s.execute(select(table.date, table.symbol_id, table.close).where(
        table.symbol_id.in_(ids), table.date >= since, table.date <= until)
        .order_by(table.date))
    return [(d, sid, px(D(str(c)))) for d, sid, c in rows]


def _ratio(gain: Decimal, base: Decimal) -> str | None:
    return None if base == 0 else str(pct(gain / base * 100))


def _side(ccy: str, dates: list[date], entries: list, trades: list,
          closes: list[tuple[date, int, Decimal]]) -> dict:
    balance = flows = moved_in = Decimal(0)
    held: dict[int, Decimal] = defaultdict(Decimal)
    price: dict[int, Decimal] = {}
    ei = ti = ci = 0
    start = value = Decimal(0)
    first_flows = first_in = Decimal(0)
    series = []
    for i, d in enumerate(dates):
        while ei < len(entries) and entries[ei].date <= d:
            e = entries[ei]
            balance += e.amount
            if e.kind in FLOWS:
                flows += e.amount
                moved_in += max(e.amount, Decimal(0))
            ei += 1
        while ci < len(closes) and closes[ci][0] <= d:
            price[closes[ci][1]] = closes[ci][2]
            ci += 1
        while ti < len(trades) and trades[ti].fill_date <= d:
            t = trades[ti]
            held[t.symbol_id] += t.shares if t.side == "BUY" else -t.shares
            price.setdefault(t.symbol_id, t.price)  # no close yet: its trade price
            ti += 1
        value = balance + sum((n * price[sid] for sid, n in held.items() if n), Decimal(0))
        if i == 0:
            start, first_flows, first_in = value, flows, moved_in
        gain = value - start - (flows - first_flows)
        series.append({"date": d.isoformat(), "value": str(cash(value)),
                       "pct": _ratio(gain, start + moved_in - first_in)})
    net = flows - first_flows
    gain = value - start - net
    return {
        "used": bool(entries or trades), "currency": ccy,
        "start_value": str(cash(start)), "end_value": str(cash(value)),
        "flows": str(cash(net)), "gain": str(cash(gain)),
        "pct": _ratio(gain, start + moved_in - first_in) if dates else None,
        "series": series,
    }


def _buy_and_hold_sides(s: Session, rep: DayReplay, dates: list[date]) -> dict:
    """Buy-and-hold's CAD stocks in C$ and its USD stocks in US$, each side from its own
    first-day value (0 % before the first day); a side without stocks is None."""
    from invstr.paper.replay import buy_and_hold_holdings  # it imports this package

    held = buy_and_hold_holdings(s, rep) if dates else None
    if held is None:
        return {}
    out = {}
    for ccy in SIDES:
        ids = [sid for sid in held.shares if (sid in held.usd) == (ccy == "USD")]
        if not ids:
            out[ccy] = None
            continue
        start = sum((held.shares[sid] * held.first[sid] for sid in ids), Decimal(0))
        price = {sid: held.first[sid] for sid in ids}
        closes = _closes(s, "INVESTING", set(ids), rep.start, dates[-1])
        ci, value, series = 0, start, []
        for d in dates:
            if d < rep.start:
                series.append({"date": d.isoformat(), "pct": str(pct(Decimal(0)))})
                continue
            while ci < len(closes) and closes[ci][0] <= d:
                price[closes[ci][1]] = closes[ci][2]
                ci += 1
            value = sum((held.shares[sid] * price[sid] for sid in ids), Decimal(0))
            series.append({"date": d.isoformat(), "pct": _ratio(value - start, start)})
        out[ccy] = {"gain": str(cash(value - start)), "pct": _ratio(value - start, start),
                    "series": series}
    return out
