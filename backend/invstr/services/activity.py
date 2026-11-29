"""The Activity page: trade row extras, a period summary and the CSV export."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.direction import CLOSING_SIDES, OPENING_SIDES, closing_pct
from invstr.models import AccountFlow, CashEntry, Position, Strategy, Symbol, Trade
from invstr.money import cash
from invstr.paper.cash import net_deposits_cad

CCYS = ("CAD", "USD")


def pnl_pct(t: Trade) -> Decimal | None:
    """A sell's or cover's realized P&L as a % of `avg_cost x shares` (None for buys, shorts
    and old sells)."""
    pct = closing_pct(t)
    return None if pct is None else cash(pct)


def strategy_names(s: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(s.execute(select(Strategy.id, Strategy.name).where(Strategy.id.in_(ids))).all())


def summary(s: Session, account_id: int, today: date, since: date | None) -> dict:
    """Over `since`..`today` (all time without `since`): net deposits in CAD (imports
    included, like the dashboard), realized P&L, fees (commissions + FX fees) and borrow fees
    per currency, and the number of buys (shorts included) and sells (covers included).
    `net_deposits_cad` is None when a USD entry has no rate."""
    try:
        net = net_deposits_cad(s, today, account_id=account_id)
        if since is not None:
            net -= net_deposits_cad(s, since - timedelta(days=1), account_id=account_id)
        net = cash(net)
    except RuntimeError:
        net = None
    trades = select(Trade.side, Trade.currency, Trade.realized_pnl).join(
        Position, Position.id == Trade.position_id).where(
        Position.account_id == account_id, Trade.fill_date <= today)
    fees_q = select(CashEntry.kind, CashEntry.currency, CashEntry.amount).where(
        CashEntry.account_id == account_id, CashEntry.date <= today,
        CashEntry.kind.in_(("COMMISSION", "FX_CHARGE", "BORROW_FEE")))
    if since is not None:
        trades = trades.where(Trade.fill_date >= since)
        fees_q = fees_q.where(CashEntry.date >= since)
    pnl = dict.fromkeys(CCYS, Decimal(0))
    fees = dict.fromkeys(CCYS, Decimal(0))
    borrow = dict.fromkeys(CCYS, Decimal(0))
    buys = sells = 0
    for side, ccy, rp in s.execute(trades):
        if side in OPENING_SIDES:
            buys += 1
        elif side in CLOSING_SIDES:
            sells += 1
            pnl[ccy] += rp or 0
    for kind, ccy, amt in s.execute(fees_q):
        (borrow if kind == "BORROW_FEE" else fees)[ccy] -= amt
    return {"since": since, "net_deposits_cad": net,
            "realized_pnl": {k: cash(v) for k, v in pnl.items()},
            "fees": {k: cash(v) for k, v in fees.items()},
            "borrow_fees": {k: cash(v) for k, v in borrow.items()},
            "buys": buys, "sells": sells}


CSV_HEADER = ["date", "type", "kind", "ticker", "side", "shares", "price", "currency",
              "amount", "realized_pnl", "strategy", "note"]


def _text(v: str) -> str:
    """Keeps a spreadsheet from running a note or ticker as a formula."""
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


def ledger_csv(s: Session, account_id: int) -> str:
    """Every cash entry, trade and import flow of the account, oldest first."""
    rows: list[tuple] = []
    for e in s.scalars(select(CashEntry).where(CashEntry.account_id == account_id)):
        rows.append(((e.date, 0, e.id), [e.date, "cash", e.kind, "", "", "", "", e.currency,
                                        e.amount, "", "", _text(e.note or "")]))
    trade_rows = s.execute(
        select(Trade, Symbol, Position).join(Position, Position.id == Trade.position_id)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == account_id)).all()
    names = strategy_names(s, {p.strategy_id for _, _, p in trade_rows if p.strategy_id})
    for t, sym, pos in trade_rows:
        rows.append(((t.fill_date, 1, t.id), [
            t.fill_date, "trade", t.side, _text(sym.ticker), t.side, t.shares, t.price, t.currency, "",
            "" if t.realized_pnl is None else t.realized_pnl,
            _text(names.get(pos.strategy_id, "")) if pos.strategy_id else "", t.reason]))
    for f in s.scalars(select(AccountFlow).where(AccountFlow.account_id == account_id)):
        rows.append(((f.date, 2, f.id), [f.date, "flow", f.kind, "", "", "", "", "CAD",
                                        f.amount_cad, "", "", _text(f.note or "")]))
    rows.sort(key=lambda r: r[0])
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_HEADER)
    for _, r in rows:
        w.writerow([v.isoformat() if isinstance(v, date) else str(v) for v in r])
    return out.getvalue()
