from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import RSI_STRATEGY_NAME, create_account
from invstr.app_settings import get_app_settings
from invstr.calendar import TORONTO, latest_completed_session
from invstr.day.library import DAY_LIBRARY, DAY_SHORT_LIBRARY
from invstr.day.rules import DayStrategyDef
from invstr.models import Account, SettingKV, Strategy, Watchlist
from invstr.strategy.library import LIBRARY, SHORT_LIBRARY
from invstr.strategy.rules import SEED_RSI_DEF, StrategyDef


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
    add_strategy_library(s)
    add_short_strategy_library(s)
    add_day_strategy_library(s)
    add_day_short_strategy_library(s)
    if s.scalar(select(Watchlist).where(Watchlist.name == "Main")) is None:
        s.add(Watchlist(name="Main"))
    s.flush()
    if s.scalar(select(Account.id).limit(1)) is None:
        create_account(s, "Paper account",
                       starting_cash_cad=get_app_settings(s).starting_cash_cad, on=today)
    s.commit()


LIBRARY_KEY = "strategy_library"
LIBRARY_VERSION = "1"


def add_strategy_library(s: Session) -> None:
    """Add the well-known strategies once per install (a setting remembers it, so a strategy
    the owner deletes doesn't come back). A name already in use is left alone. Flushes."""
    done = s.get(SettingKV, LIBRARY_KEY)
    if done is not None and done.value >= LIBRARY_VERSION:
        return
    for name, definition in LIBRARY:
        if s.scalar(select(Strategy.id).where(Strategy.name == name)) is None:
            s.add(Strategy(name=name, active=True,
                           definition=StrategyDef.model_validate(definition).model_dump(mode="json")))
    if done is None:
        s.add(SettingKV(key=LIBRARY_KEY, value=LIBRARY_VERSION))
    else:
        done.value = LIBRARY_VERSION
    s.flush()


SHORTS_KEY = "strategy_library_shorts"


def add_short_strategy_library(s: Session) -> None:
    """Add the short strategies once per install, like add_strategy_library (separate setting, so
    installs that already have the long library still get them once). Flushes."""
    if s.get(SettingKV, SHORTS_KEY) is not None:
        return
    for name, definition in SHORT_LIBRARY:
        if s.scalar(select(Strategy.id).where(Strategy.name == name)) is None:
            s.add(Strategy(name=name, active=True,
                           definition=StrategyDef.model_validate(definition).model_dump(mode="json")))
    s.add(SettingKV(key=SHORTS_KEY, value="1"))
    s.flush()


DAY_LIBRARY_KEY = "day_strategy_library"


def add_day_strategy_library(s: Session) -> None:
    """Add the day-trading strategies once per install, inactive and without a watchlist. A name
    already in use is left alone; a deleted one is not re-added. Flushes."""
    if s.get(SettingKV, DAY_LIBRARY_KEY) is not None:
        return
    for name, definition in DAY_LIBRARY:
        if s.scalar(select(Strategy.id).where(Strategy.name == name)) is None:
            s.add(Strategy(name=name, kind="DAY", active=False,
                           definition=DayStrategyDef.model_validate(definition).model_dump(mode="json")))
    s.add(SettingKV(key=DAY_LIBRARY_KEY, value="1"))
    s.flush()


DAY_SHORTS_KEY = "day_strategy_library_shorts"


def add_day_short_strategy_library(s: Session) -> None:
    """Add the day short strategies once per install, like add_day_strategy_library (separate
    setting, so installs that already have the day library still get them once). Flushes."""
    if s.get(SettingKV, DAY_SHORTS_KEY) is not None:
        return
    for name, definition in DAY_SHORT_LIBRARY:
        if s.scalar(select(Strategy.id).where(Strategy.name == name)) is None:
            s.add(Strategy(name=name, kind="DAY", active=False,
                           definition=DayStrategyDef.model_validate(definition).model_dump(mode="json")))
    s.add(SettingKV(key=DAY_SHORTS_KEY, value="1"))
    s.flush()
