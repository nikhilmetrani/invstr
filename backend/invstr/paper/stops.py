"""Stop-loss processing against each day's bar."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.data.store import FxResult, bar_on
from invstr.models import Symbol, Trade
from invstr.money import px
from invstr.paper.positions import open_positions, sell_shares
from invstr.paper.valuation import fx_on_or_before


def process_stops(
    s: Session, d: date, fx: FxResult | None = None, *, account_id: int,
    skip_symbols: frozenset[int] | set[int] = frozenset(),
) -> list[Trade]:
    """Sell every OPEN position of the account whose bar on `d` traded at or below its stop.

    Fills at the stop, or at the open if the stock gapped below it. A position without a
    stop (an imported holding) is never sold. `fx` (for recording the rate on USD trades)
    defaults to the latest stored rate <= d. Symbols in `skip_symbols` (price history
    changed unexplained) are left alone. Only flushes.
    """
    commission = account_settings(s, account_id).commission_per_trade
    trades: list[Trade] = []
    for pos in open_positions(s, account_id=account_id):
        if pos.stop_price is None:
            continue
        if pos.opened_on > d:  # replaying an earlier day: not held yet
            continue
        if pos.symbol_id in skip_symbols:
            continue
        b = bar_on(s, pos.symbol_id, d)
        if b is None or px(b.low) > pos.stop_price:
            continue
        price = min(px(b.open), pos.stop_price)  # gap down fills at the open
        rate = Decimal(1)
        if s.get(Symbol, pos.symbol_id).currency == "USD":
            if fx is None:
                fx = fx_on_or_before(s, d)
            if fx is None:
                raise RuntimeError("no USD/CAD rate available")
            rate = fx.rate
        trades.append(sell_shares(
            s, pos, pos.shares, price=price, on=d, reason="STOP", commission=commission,
            fx_rate=rate,
        ))
    return trades
