from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.app_settings import get_app_settings
from invstr.models import CashEntry, Strategy, Watchlist
from invstr.money import cash
from invstr.strategy.rules import SEED_RSI_DEF

RSI_STRATEGY_NAME = "RSI 30/70"


def seed(s: Session, today: date) -> None:
    """Idempotent: creates defaults only when absent."""
    if s.scalar(select(Strategy).where(Strategy.name == RSI_STRATEGY_NAME)) is None:
        s.add(Strategy(name=RSI_STRATEGY_NAME, definition=SEED_RSI_DEF, active=True))
    if s.scalar(select(Watchlist).where(Watchlist.name == "Main")) is None:
        s.add(Watchlist(name="Main"))
    if s.scalar(select(CashEntry).where(CashEntry.kind == "DEPOSIT")) is None:
        s.add(CashEntry(
            date=today, currency="CAD",
            amount=cash(get_app_settings(s).starting_cash_cad),
            kind="DEPOSIT", note="Starting paper cash",
        ))
    s.commit()
