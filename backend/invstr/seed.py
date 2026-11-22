from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import RSI_STRATEGY_NAME, create_account
from invstr.app_settings import get_app_settings
from invstr.calendar import TORONTO, latest_completed_session
from invstr.models import Account, Strategy, Watchlist
from invstr.strategy.rules import SEED_RSI_DEF


def starting_deposit_date(now: datetime, tz: ZoneInfo = TORONTO) -> date:
    """min(today, latest completed session): the first catch-up runs that session, so the
    starting cash must already be there for its snapshot (else history starts at 0)."""
    today = now.astimezone(tz).date()
    session = latest_completed_session(now)
    return today if session is None else min(today, session)


def seed(s: Session, today: date) -> None:
    """Idempotent: creates defaults only when absent. `today` dates the starting deposit
    (see starting_deposit_date)."""
    if s.scalar(select(Strategy).where(Strategy.name == RSI_STRATEGY_NAME)) is None:
        s.add(Strategy(name=RSI_STRATEGY_NAME, definition=SEED_RSI_DEF, active=True))
    if s.scalar(select(Watchlist).where(Watchlist.name == "Main")) is None:
        s.add(Watchlist(name="Main"))
    s.flush()
    if s.scalar(select(Account.id).limit(1)) is None:
        create_account(s, "Paper account",
                       starting_cash_cad=get_app_settings(s).starting_cash_cad, on=today)
    s.commit()
