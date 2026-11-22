"""Account valuation in CAD, daily snapshots, and time-weighted return."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from invstr.data.store import FxResult, last_close_on_or_before
from invstr.models import Account, AccountSnapshot, FxRate, Position, Symbol, Trade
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


def _held_on(s: Session, d: date, account_id: int) -> list[tuple[Position, int, str]]:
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
            Position.account_id == account_id,
            Position.status.in_(("OPEN", "CLOSED", "REPLACED")),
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


def account_value(s: Session, d: date, fx: FxResult | None = None, *, account_id: int,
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
    bal = balances(s, as_of=d, account_id=account_id)
    held = _held_on(s, d, account_id)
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


def snapshot(s: Session, d: date, fx: FxResult, *, account_id: int) -> AccountSnapshot:
    v = account_value(s, d, fx, account_id=account_id)
    values = {"total_cad": v.total_cad, "net_deposits_cad": net_deposits_cad(s, d, account_id=account_id),
              "usd_cad": fx.rate, "stale_fx": fx.stale}
    row = s.get(AccountSnapshot, (account_id, d))
    if row is None:
        row = AccountSnapshot(account_id=account_id, date=d, **values)
        s.add(row)
    else:
        for k, val in values.items():
            setattr(row, k, val)
    s.flush()
    return row


def twr(s: Session, start: date, end: date, *, account_id: int) -> Decimal:
    """Chained daily return over snapshots in [start, end]; the first one is the base.

    Each link is (V_t - F_t) / V_{t-1}, with F_t the deposits since the previous snapshot.
    """
    snaps = list(
        s.scalars(
            select(AccountSnapshot)
            .where(AccountSnapshot.account_id == account_id, AccountSnapshot.date >= start, AccountSnapshot.date <= end)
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


def all_accounts_summary(s: Session, d: date) -> list[dict]:
    """Per-account value on `d` and its change since the previous snapshot, plus a total row.

    change_pct is in percent and strips net deposits and imports (a one-day TWR link); None
    without a prior snapshot. The total row (account_id None) sums the value and chains the same way.
    """
    rows: list[dict] = []
    total = cur_with_prev = prev_total = flow_total = Decimal(0)
    for acc in s.scalars(select(Account).order_by(Account.id)):
        v = account_value(s, d, account_id=acc.id)
        prev = s.scalar(
            select(AccountSnapshot)
            .where(AccountSnapshot.account_id == acc.id, AccountSnapshot.date < d)
            .order_by(AccountSnapshot.date.desc()).limit(1)
        )
        change = None
        if prev is not None and prev.total_cad > 0:
            flow = net_deposits_cad(s, d, account_id=acc.id) - prev.net_deposits_cad
            change = ((v.total_cad - flow) / prev.total_cad - 1) * 100
            cur_with_prev += v.total_cad
            prev_total += prev.total_cad
            flow_total += flow
        total += v.total_cad
        rows.append({"account_id": acc.id, "name": acc.name, "platform": acc.platform,
                     "total_cad": v.total_cad, "change_pct": change})
    total_change = (((cur_with_prev - flow_total) / prev_total - 1) * 100) if prev_total > 0 else None
    rows.append({"account_id": None, "name": "Total", "platform": "",
                 "total_cad": cash(total), "change_pct": total_change})
    return rows
