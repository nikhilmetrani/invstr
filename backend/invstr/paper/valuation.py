"""Account valuation in CAD, daily snapshots, and time-weighted return."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from invstr.data.store import FxResult, last_close_on_or_before
from invstr.direction import CLOSING_SIDES, OPENING_SIDES, SHORT, market_value
from invstr.models import (
    Account,
    AccountFlow,
    AccountSnapshot,
    CashEntry,
    FxRate,
    Position,
    Symbol,
    Trade,
)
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
    short_cad: Decimal = Decimal("0.00")  # <= 0: the shorts' buy-back value
    collateral_cad: Decimal = Decimal("0.00")  # collateral locked by shorts held at end of d


def short_room_cad(v: Valuation, max_short_pct: Decimal | None) -> Decimal | None:
    """Room under the short cap in CAD: max_short_pct of the total less the shorts held
    (negative when over it); None without a cap."""
    if max_short_pct is None:
        return None
    return max_short_pct * v.total_cad / 100 - abs(v.short_cad)


def fx_on_or_before(s: Session, d: date) -> FxResult | None:
    row = s.execute(
        select(FxRate).where(FxRate.date <= d).order_by(FxRate.date.desc()).limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return FxResult(row.usd_cad, row.date, row.date < d, row.source)


def _later_shares(s: Session, d: date, sides: tuple[str, ...]) -> dict[int, Decimal]:
    """Shares traded on `sides` after `d`, per position (summed exactly, not in SQL)."""
    out: dict[int, Decimal] = {}
    for pid, n in s.execute(select(Trade.position_id, Trade.shares)
                            .where(Trade.side.in_(sides), Trade.fill_date > d)):
        out[pid] = out.get(pid, Decimal(0)) + n
    return out


def _held_on(s: Session, d: date, account_id: int) -> list[tuple[Position, Decimal, str]]:
    """(position, shares held at end of d, currency) for positions open at the end of d.

    A position holds its shares less later buys plus later partial sells. A closing sell
    leaves the position's shares as they were, so it is not added back.
    """
    later_buys = _later_shares(s, d, OPENING_SIDES)
    later_sells = _later_shares(s, d, CLOSING_SIDES)
    closing = dict(s.execute(
        select(Trade.position_id, Trade.shares)
        .join(Position, Position.id == Trade.position_id)
        .where(Position.account_id == account_id, Position.status == "CLOSED",
               Trade.side.in_(CLOSING_SIDES), Trade.fill_date > d,
               Trade.id.in_(select(func.max(Trade.id)).where(Trade.side.in_(CLOSING_SIDES))
                            .group_by(Trade.position_id)))
    ).all())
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
        partial_sells = (later_sells.get(pos.id) or 0) - closing.get(pos.id, 0)
        shares = pos.shares + partial_sells - (later_buys.get(pos.id) or 0)
        if shares > 0:
            out.append((pos, shares, ccy))
    return out


def holdings_value_cad(s: Session, held: list[tuple[Position, Decimal, str]], d: date,
                       rate: Decimal | None) -> Decimal | None:
    """Signed CAD value of (position, shares, currency) rows at the last close <= d
    (avg_cost if no bar): negative for shorts.

    None when there are USD holdings and no rate."""
    total = Decimal(0)
    for pos, shares, ccy in held:
        if ccy == "USD" and rate is None:
            return None
        b = last_close_on_or_before(s, pos.symbol_id, d)
        price = px(b.close) if b is not None else pos.avg_cost
        total += market_value(pos.direction, shares, price) * (rate if ccy == "USD" else 1)
    return cash(total)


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
    holdings_cad = holdings_value_cad(s, held, d, rate)
    total = cash(bal["CAD"] + bal["USD"] * rate + holdings_cad)
    shorts = [row for row in held if row[0].direction == SHORT]
    short_cad = holdings_value_cad(s, shorts, d, rate)
    # Collateral of the shorts held at the end of d (a partly covered short's stored
    # collateral is its current amount).
    collateral_cad = cash(sum(
        ((pos.collateral or Decimal(0)) * (rate if ccy == "USD" else 1) for pos, _, ccy in shorts),
        Decimal(0)))
    return Valuation(bal["CAD"], bal["USD"], holdings_cad, total, rate, stale,
                     short_cad, collateral_cad)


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


def _chain(points: list[tuple[Decimal, Decimal]]) -> Decimal:
    """Chained return over (total_cad, net_deposits_cad) points; the first is the base.

    Each link is (V_t - F_t) / V_{t-1}, with F_t the change in net deposits.
    """
    growth = Decimal(1)
    for (prev_total, prev_net), (total, net) in pairwise(points):
        if prev_total <= 0:
            continue
        growth *= (total - (net - prev_net)) / prev_total
    return growth - 1


def twr(s: Session, start: date, end: date, *, account_id: int) -> Decimal:
    """Chained daily return over snapshots in [start, end]; the first one is the base."""
    snaps = s.scalars(
        select(AccountSnapshot)
        .where(AccountSnapshot.account_id == account_id,
               AccountSnapshot.date >= start, AccountSnapshot.date <= end)
        .order_by(AccountSnapshot.date)
    )
    return _chain([(x.total_cad, x.net_deposits_cad) for x in snaps])


Point = tuple[Decimal, Decimal]  # (total_cad, net_deposits_cad)


def start_point(s: Session, account_id: int) -> tuple[date, Point] | None:
    """The account's starting point: worth exactly its first day's deposits (and import
    flows), dated the day before them, so the since-start return counts from the money put
    in, not from the first snapshot (a day account trades before its first snapshot, and
    one with none yet would have no return at all). None for an account with no money in."""
    first = min((x for x in (
        s.scalar(select(func.min(CashEntry.date)).where(
            CashEntry.account_id == account_id, CashEntry.kind.in_(("DEPOSIT", "WITHDRAWAL")))),
        s.scalar(select(func.min(AccountFlow.date)).where(AccountFlow.account_id == account_id)),
    ) if x is not None), default=None)
    if first is None:
        return None
    net = net_deposits_cad(s, first, account_id=account_id)
    return first - timedelta(days=1), (net, net)


def _points_with_live(s: Session, d: date, account_id: int,
                      live: Point | None = None) -> tuple[dict[date, Point], dict[date, Point]]:
    """(snapshot points on or before d, the same plus a live point for d if d has none).

    The live point is `live` if given, else account_value and net_deposits_cad on d."""
    pts = {
        x.date: (x.total_cad, x.net_deposits_cad)
        for x in s.scalars(
            select(AccountSnapshot)
            .where(AccountSnapshot.account_id == account_id, AccountSnapshot.date <= d)
        )
    }
    base = start_point(s, account_id)
    if base is not None and base[0] < d and (not pts or base[0] < min(pts)):
        pts[base[0]] = base[1]
    if d in pts:
        return pts, pts
    if live is None:
        v = account_value(s, d, account_id=account_id)
        live = (v.total_cad, net_deposits_cad(s, d, account_id=account_id))
    return pts, {**pts, d: live}


def _since_start(pts: dict[date, Point], pts_with_d: dict[date, Point]) -> Decimal | None:
    if not pts:  # no first snapshot on or before d
        return None
    return _chain([pts_with_d[k] for k in sorted(pts_with_d)]) * 100


def since_start_pct(s: Session, d: date, *, account_id: int,
                    live: Point | None = None) -> Decimal | None:
    """Time-weighted return in percent from the account's first snapshot to d, with a live
    point for d when it has no snapshot (as all_accounts_summary). None without one."""
    return _since_start(*_points_with_live(s, d, account_id, live))


def all_accounts_summary(s: Session, d: date) -> list[dict]:
    """Per-account value on `d` and its since-start return, plus a total row.

    change_pct is the time-weighted return in percent from the account's first snapshot
    on or before `d` to `d` (None without one). `d` itself uses its snapshot if there is
    one, else account_value and net_deposits_cad. The total row (account_id None) sums
    the accounts' totals and net deposits per date (each account carried forward from its
    latest snapshot, zero before its first) and chains them the same way.
    """
    rows: list[dict] = []
    series: list[dict[date, tuple[Decimal, Decimal]]] = []
    snap_dates: list[set[date]] = []
    for acc in s.scalars(select(Account).where(Account.kind != "REPLAY").order_by(Account.id)):
        pts, pts_with_d = _points_with_live(s, d, acc.id)
        series.append(pts_with_d)
        snap_dates.append(set(pts))
        rows.append({"account_id": acc.id, "name": acc.name, "platform": acc.platform,
                     "kind": acc.kind, "total_cad": pts_with_d[d][0],
                     "change_pct": _since_start(pts, pts_with_d)})
    first_snap = min((k for pts in snap_dates for k in pts), default=None)
    dates = sorted({k for pts in series for k in pts})
    total_points = []
    for day in dates:
        if first_snap is None or day < first_snap:
            continue
        tot = net = Decimal(0)
        for pts in series:
            prior = [k for k in pts if k <= day]
            if prior:
                t_, n_ = pts[max(prior)]
                tot += t_
                net += n_
        total_points.append((tot, net))
    total_change = _chain(total_points) * 100 if first_snap is not None else None
    rows.append({"account_id": None, "name": "Total", "platform": "", "kind": None,
                 "total_cad": cash(sum((r["total_cad"] for r in rows), Decimal(0))),
                 "change_pct": total_change})
    return rows


RANGE_DAYS = {"1W": 7, "1M": 30, "3M": 91, "1Y": 365}


def today_change_cad(s: Session, today: date, total: Decimal, *, account_id: int) -> Decimal:
    """Today's total less the previous snapshot's, net of deposits and withdrawals since."""
    prev = s.scalar(select(AccountSnapshot).where(
        AccountSnapshot.account_id == account_id, AccountSnapshot.date < today
    ).order_by(AccountSnapshot.date.desc()).limit(1))
    if prev is None:
        return Decimal("0.00")
    flows = net_deposits_cad(s, today, account_id=account_id) - prev.net_deposits_cad
    return cash(total - prev.total_cad - flows)
