"""Stop-loss processing against each day's bar."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from invstr.app_settings import AppSettings
from invstr.data.store import FxResult, bar_on
from invstr.models import Symbol, Trade
from invstr.money import px
from invstr.paper.positions import close_position, open_positions
from invstr.paper.valuation import fx_on_or_before


def process_stops(
    s: Session, d: date, settings: AppSettings, fx: FxResult | None = None
) -> list[Trade]:
    """Sell every OPEN position whose bar on `d` traded at or below its stop.

    Fills at the stop, or at the open if the stock gapped below it. `fx` (for recording
    the rate on USD trades) defaults to the latest stored rate <= d. Only flushes.
    """
    trades: list[Trade] = []
    for pos in open_positions(s):
        if pos.opened_on > d:  # replaying an earlier day: not held yet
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
        trades.append(close_position(
            s, pos, price=price, on=d, reason="STOP",
            commission=settings.commission_per_trade, fx_rate=rate,
        ))
    return trades
