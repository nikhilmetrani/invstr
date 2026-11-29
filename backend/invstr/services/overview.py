"""The All accounts page: every account's value and limits, the holdings across accounts and
the combined value history. Money is `Decimal`, sent as strings."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from invstr.accounts import day_settings
from invstr.api.schemas import jsonable
from invstr.calendar import TORONTO
from invstr.data.store import last_close_on_or_before
from invstr.day.limits import LossUnknown, buys_on, daily_loss, open_count
from invstr.direction import sign
from invstr.models import Account, AccountSnapshot, Order, Position, Symbol
from invstr.money import cash, px, qty_str
from invstr.paper.cash import net_deposits_cad
from invstr.paper.plans import attention
from invstr.paper.valuation import RANGE_DAYS, fx_on_or_before, today_change_cad
from invstr.services.accounts import summary_rows

ZERO = Decimal(0)
SPARK_DAYS = 30


def _count(s, model, account_id: int, status_col, status: str) -> int:
    return s.scalar(select(func.count()).select_from(model).where(
        model.account_id == account_id, status_col == status))


def _spark(s, account_id: int, today: date) -> list[str]:
    return [str(t) for t in s.scalars(
        select(AccountSnapshot.total_cad).where(
            AccountSnapshot.account_id == account_id,
            AccountSnapshot.date > today - timedelta(days=SPARK_DAYS),
            AccountSnapshot.date <= today).order_by(AccountSnapshot.date))]


def _day_view(s, account_id: int, today: date, now: datetime) -> dict:
    settings = day_settings(s, account_id)
    day = now.astimezone(TORONTO).date()
    at = now.astimezone(UTC).replace(tzinfo=None)
    used = limit = None
    hit = False
    try:
        loss = daily_loss(s, account_id, day=day, at=at, settings=settings)
        used, limit, hit = max(-loss.pnl_cad, ZERO), loss.limit_cad, loss.reached
    except LossUnknown:
        pass
    return {"open": open_count(s, account_id), "open_limit": settings.max_open_positions,
            "trades": buys_on(s, account_id, day), "trades_limit": settings.max_trades_per_day,
            "loss_used": used, "loss_limit": limit, "loss_hit": hit}


def account_today_change(s, kind: str, account_id: int, today: date, total: Decimal,
                         now: datetime) -> Decimal:
    """Today's change in CAD. A DAY account uses its live day P&L (as the live page does), else
    the total minus the previous snapshot."""
    if kind == "DAY":
        try:
            loss = daily_loss(s, account_id, day=now.astimezone(TORONTO).date(),
                              at=now.astimezone(UTC).replace(tzinfo=None),
                              settings=day_settings(s, account_id))
            return cash(loss.pnl_cad)
        except LossUnknown:
            pass
    return today_change_cad(s, today, total, account_id=account_id)


def _group(rows: list[dict]) -> dict:
    return {"total_cad": cash(sum((r["total_cad"] for r in rows), ZERO)),
            "today_change_cad": cash(sum((r["today_change_cad"] for r in rows), ZERO)),
            "since_start_cad": cash(sum((r["since_start_cad"] for r in rows), ZERO)),
            "count": len(rows)}


def _holdings(s, today: date, total: Decimal) -> list[dict]:
    fx = fx_on_or_before(s, today)
    """One row per stock and direction (a stock held long in one account and short in another
    gets two rows): positive shares, a signed value (a short is owed, so negative)."""
    by_symbol: dict[tuple[int, str], dict] = {}
    for pos, acc in s.execute(
            select(Position, Account).join(Account, Account.id == Position.account_id)
            .where(Position.status == "OPEN", Account.kind != "REPLAY")
            .order_by(Position.id)):
        h = by_symbol.setdefault((pos.symbol_id, pos.direction), {"shares": ZERO, "accounts": {}})
        h["shares"] += pos.shares
        h["accounts"].setdefault(acc.id, acc.name)
    out = []
    for (sid, way), h in by_symbol.items():
        sym = s.get(Symbol, sid)
        last = last_close_on_or_before(s, sid, today)
        value = pct = chg = None
        if last is not None:
            rate = Decimal(1) if sym.currency == "CAD" else (fx.rate if fx else None)
            if rate is not None:
                value = cash(sign(way) * h["shares"] * px(last.close) * rate)
                if total != 0:
                    pct = cash(value / total * 100)
            prev = last_close_on_or_before(s, sid, last.date - timedelta(days=1))
            if prev is not None and px(prev.close) != 0:
                chg = cash((px(last.close) / px(prev.close) - 1) * 100)
        out.append({"symbol_id": sid, "ticker": sym.ticker, "currency": sym.currency,
                    "direction": way, "shares": qty_str(h["shares"]), "value_cad": value, "pct_of_total": pct,
                    "day_change_pct": chg,
                    "accounts": [{"id": i, "name": n} for i, n in sorted(h["accounts"].items())]})
    out.sort(key=lambda r: (r["value_cad"] is None, -(r["value_cad"] or ZERO), r["ticker"]))
    return out


def overview(s, today: date, *, now: datetime) -> dict:
    summary = summary_rows(s, today)
    total_row = summary[-1]
    kinds = {a.id: a for a in s.scalars(select(Account).where(Account.kind != "REPLAY"))}
    rows = []
    for r in summary[:-1]:
        aid, acc = r["account_id"], kinds[r["account_id"]]
        total = r["total_cad"]
        today_chg = account_today_change(s, acc.kind, aid, today, total, now)
        since = cash(total - net_deposits_cad(s, today, account_id=aid))
        day = acc.kind == "DAY"
        rows.append({
            "id": aid, "name": r["name"], "platform": r["platform"], "kind": r["kind"],
            "total_cad": total, "today_change_cad": today_chg, "since_start_cad": since,
            "change_pct": r["change_pct"], "spark": _spark(s, aid, today),
            "plan_items": 0 if day else len(attention(s, aid, today)),
            "investing": None if day else {
                "holdings": _count(s, Position, aid, Position.status, "OPEN"),
                "orders": _count(s, Order, aid, Order.status, "PENDING"),
                "auto_trade": acc.auto_trade},
            "day": _day_view(s, aid, today, now) if day else None})
    total = {**_group(rows), "change_pct": total_row["change_pct"]}
    del total["count"]
    groups = {k: _group([r for r in rows if r["kind"] == k]) for k in ("INVESTING", "DAY")}
    return jsonable({"total": total, "groups": groups, "accounts": rows,
                     "holdings": _holdings(s, today, total["total_cad"])})


def combined_history(s, today: date, range_: str, kind: str | None = None) -> list[dict]:
    """Per snapshot date, the accounts' totals, each carried forward from its latest snapshot
    (zero before its first)."""
    q = select(Account.id).where(Account.kind != "REPLAY")
    if kind:
        q = q.where(Account.kind == kind)
    ids = set(s.scalars(q))
    series: dict[int, list[tuple[date, Decimal]]] = {i: [] for i in ids}
    for aid, d, t in s.execute(select(AccountSnapshot.account_id, AccountSnapshot.date,
                                      AccountSnapshot.total_cad)
                                .where(AccountSnapshot.account_id.in_(ids))
                                .order_by(AccountSnapshot.date)):
        series[aid].append((d, t))
    dates = sorted({d for pts in series.values() for d, _ in pts})
    cutoff = None if range_ == "ALL" else today - timedelta(days=RANGE_DAYS[range_])
    out = []
    for day in dates:
        if cutoff is not None and day < cutoff:
            continue
        tot = ZERO
        for pts in series.values():
            prior = [t for d, t in pts if d <= day]
            if prior:
                tot += prior[-1]
        out.append({"date": day, "total_cad": cash(tot)})
    return jsonable(out)
