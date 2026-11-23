"""Claude's record next to the owner's: positions Claude opened vs the owner's manual ones, and
strategies Claude created vs the owner's. Shared by the HTTP route and the MCP tool."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from invstr.api.schemas import jsonable
from invstr.data.store import last_close_on_or_before
from invstr.models import Account, AccountStrategy, Order, Position, Strategy, Symbol, Trade
from invstr.money import cash
from invstr.paper.metrics import trade_stats
from invstr.paper.valuation import fx_on_or_before
from invstr.services.strategies import _compare_row

CLAUDE = "claude"


def _since(s) -> date | None:
    first = s.scalar(select(func.min(Order.created_at)).where(Order.created_by == CLAUDE))
    return None if first is None else first.date()


OWNER_MANUAL = (Position.strategy_id.is_(None), Position.source != "IMPORT",
                Position.created_by.is_(None))  # no strategy, not imported, not Claude's


def _block(s, where: tuple, *, today: date, trade_since: date | None,
           open_since: date | None) -> dict:
    q = select(Trade).join(Position, Position.id == Trade.position_id).where(*where)
    if trade_since is not None:
        q = q.where(Trade.fill_date >= trade_since)
    stats = trade_stats(list(s.scalars(q.order_by(Trade.id))))
    oq = select(Position).where(*where, Position.status == "OPEN")
    if open_since is not None:
        oq = oq.where(Position.opened_on >= open_since)
    fx = fx_on_or_before(s, today)
    open_pnl = Decimal(0)
    counted = 0
    for pos in s.scalars(oq):
        sym = s.get(Symbol, pos.symbol_id)
        bar = last_close_on_or_before(s, pos.symbol_id, today)
        rate = Decimal(1) if sym.currency == "CAD" else (None if fx is None else fx.rate)
        if bar is None or rate is None:
            continue
        open_pnl += (Decimal(str(bar.close)) - pos.avg_cost) * pos.shares * rate
        counted += 1
    return {**asdict(stats), "open_positions": counted, "open_pnl_cad": cash(open_pnl)}


def _strategy_rows(s, claude: bool) -> list[dict]:
    """Compare rows of the auto-trading accounts whose strategies Claude did (or did not) create."""
    rows = []
    for acc in s.scalars(select(Account).where(Account.auto_trade.is_(True)).order_by(Account.id)):
        made_by = list(s.scalars(select(Strategy.created_by).join(
            AccountStrategy, AccountStrategy.strategy_id == Strategy.id)
            .where(AccountStrategy.account_id == acc.id)))
        if made_by and (CLAUDE in made_by) == claude:
            rows.append(_compare_row(s, acc))
    return rows


def scorecard(s, today: date) -> dict:
    since = _since(s)
    mine = _block(s, (Position.created_by == CLAUDE,), today=today, trade_since=None,
                  open_since=None)
    owner = _block(s, OWNER_MANUAL, today=today, trade_since=since, open_since=since)
    return jsonable({"since": since, "positions": {"claude": mine, "owner": owner},
                     "strategies": {"claude": _strategy_rows(s, True),
                                    "owner": _strategy_rows(s, False)}})
