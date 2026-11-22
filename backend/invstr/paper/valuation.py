"""Account valuation in CAD, daily snapshots, and time-weighted return."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from invstr.data.store import FxResult, last_close_on_or_before
from invstr.models import AccountSnapshot, FxRate, Position, Symbol, Trade
from invstr.money import cash, px
from invstr.paper.cash import balances, net_deposits_cad


@dataclass
class Valuation:
    cad_cash: Decimal
    usd_cash: Decimal
    holdings_cad: Decimal
    total_cad: Decimal
    usd_cad: Decimal
    stale_fx: bool


def fx_on_or_before(s: Session, d: date) -> FxResult | None:
    row = s.execute(
        select(FxRate).where(FxRate.date <= d).order_by(FxRate.date.desc()).limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return FxResult(row.usd_cad, row.date, row.date < d, row.source)


def _held_on(s: Session, d: date) -> list[tuple[Position, int, str]]:
    """(position, shares held at end of d, currency) for positions open at the end of d."""
    later_buys = dict(
        s.execute(
            select(Trade.position_id, func.sum(Trade.shares))
            .where(Trade.side == "BUY", Trade.fill_date > d)
            .group_by(Trade.position_id)
        ).all()
    )
    rows = s.execute(
        select(Position, Symbol.currency)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(
            Position.opened_on <= d,
            or_(Position.closed_on.is_(None), Position.closed_on > d),
        )
        .order_by(Position.id)
    ).all()
    out = []
    for pos, ccy in rows:
        shares = pos.shares - (later_buys.get(pos.id) or 0)
        if shares > 0:
            out.append((pos, shares, ccy))
    return out


def account_value(s: Session, d: date, fx: FxResult | None = None, *,
                  fx_fresh_on: date | None = None) -> Valuation:
    """Cash and holdings as at the end of `d`, in CAD.

    Holdings are priced at the last close <= d (falling back to avg_cost if no bar exists).
    The rate is `fx`, else the latest stored rate <= d. A fresh account with no stored rate
    and nothing in USD is still valued from its CAD cash. With `fx_fresh_on` (the latest
    completed session, from the API), the rate is stale only if dated before it, so a
    weekend or pre-17:00 view of Friday's rate is not flagged.
    """
    if fx is None:
        fx = fx_on_or_before(s, d)
    bal = balances(s, as_of=d)
    held = _held_on(s, d)
    if fx is None:
        if bal["USD"] != 0 or any(ccy == "USD" for _, _, ccy in held):
            raise RuntimeError("no USD/CAD rate available")
        rate, stale = Decimal(0), True
    else:
        rate, stale = fx.rate, fx.stale
        if fx_fresh_on is not None:
            stale = fx.rate_date < fx_fresh_on
    holdings = Decimal(0)
    for pos, shares, ccy in held:
        b = last_close_on_or_before(s, pos.symbol_id, d)
        price = px(b.close) if b is not None else pos.avg_cost
        holdings += shares * price * (rate if ccy == "USD" else 1)
    holdings_cad = cash(holdings)
    total = cash(bal["CAD"] + bal["USD"] * rate + holdings_cad)
    return Valuation(bal["CAD"], bal["USD"], holdings_cad, total, rate, stale)


def snapshot(s: Session, d: date, fx: FxResult) -> AccountSnapshot:
    v = account_value(s, d, fx)
    values = {"total_cad": v.total_cad, "net_deposits_cad": net_deposits_cad(s, d),
              "usd_cad": fx.rate, "stale_fx": fx.stale}
    row = s.get(AccountSnapshot, d)
    if row is None:
        row = AccountSnapshot(date=d, **values)
        s.add(row)
    else:
        for k, val in values.items():
            setattr(row, k, val)
    s.flush()
    return row


def twr(s: Session, start: date, end: date) -> Decimal:
    """Chained daily return over snapshots in [start, end]; the first one is the base.

    Each link is (V_t - F_t) / V_{t-1}, with F_t the deposits since the previous snapshot.
    """
    snaps = list(
        s.scalars(
            select(AccountSnapshot)
            .where(AccountSnapshot.date >= start, AccountSnapshot.date <= end)
            .order_by(AccountSnapshot.date)
        )
    )
    growth = Decimal(1)
    for prev, cur in pairwise(snaps):
        if prev.total_cad <= 0:
            continue
        flow = cur.net_deposits_cad - prev.net_deposits_cad
        growth *= (cur.total_cad - flow) / prev.total_cad
    return growth - 1
