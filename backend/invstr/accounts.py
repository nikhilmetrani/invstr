import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr.account_stocks import clean_stock_setting
from invstr.calendar import is_run_day
from invstr.models import (
    Account,
    AccountFlow,
    AccountSnapshot,
    AccountStrategy,
    CashEntry,
    DayAccountSettings,
    DayEvent,
    DayOrder,
    DayReplay,
    HoldingPlan,
    Order,
    PlanEvent,
    PlanExit,
    PlanReview,
    PlanStep,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Trade,
)
from invstr.money import cash

RSI_STRATEGY_NAME = "RSI 30/70"
_ZERO, _HUNDRED = Decimal(0), Decimal(100)
_DECIMAL_FIELDS = (
    "risk_pct", "concentration_pct", "stop_pct", "commission_per_trade", "fx_fee_value",
    "short_margin_pct", "borrow_fee_pct", "short_stop_pct",
)
_STOCK_FIELDS = ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n")
_EDITABLE = {"name", "platform", "fx_fee_kind", "auto_trade", "short_enabled", "max_short_pct",
             *_DECIMAL_FIELDS, *_STOCK_FIELDS}


class AccountNameTaken(ValueError):
    """An account with that name already exists."""


@dataclass
class AccountSettings:
    risk_pct: Decimal
    concentration_pct: Decimal
    stop_pct: Decimal
    commission_per_trade: Decimal
    fx_fee_kind: str
    fx_fee_value: Decimal
    short_enabled: bool
    short_margin_pct: Decimal
    borrow_fee_pct: Decimal
    short_stop_pct: Decimal
    max_short_pct: Decimal | None


@dataclass(frozen=True)
class DaySettings:
    max_daily_loss_kind: str
    max_daily_loss_value: Decimal
    also_sell_on_loss_limit: bool
    max_trades_per_day: int
    max_open_positions: int
    max_position_pct: Decimal
    no_buys_after: str
    slippage_pct: Decimal
    sell_at_close: bool
    sell_at_close_from: date | None


_DAY_DEFAULTS = {
    "max_daily_loss_kind": "PCT", "max_daily_loss_value": Decimal(2),
    "also_sell_on_loss_limit": False, "max_trades_per_day": 10, "max_open_positions": 5,
    "max_position_pct": Decimal(25), "no_buys_after": "15:30",
    "slippage_pct": Decimal("0.05"), "sell_at_close": True,
}
_DAY_DECIMALS = ("max_daily_loss_value", "max_position_pct", "slippage_pct")
_DAY_INTS = ("max_trades_per_day", "max_open_positions")
_DAY_BOOLS = ("also_sell_on_loss_limit", "sell_at_close")
_HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def get_account(s: Session, account_id: int) -> Account:
    acc = s.get(Account, account_id)
    if acc is None:
        raise LookupError(f"account {account_id} not found")
    return acc


def account_settings(s: Session, account_id: int) -> AccountSettings:
    a = get_account(s, account_id)
    return AccountSettings(a.risk_pct, a.concentration_pct, a.stop_pct, a.commission_per_trade,
                           a.fx_fee_kind, a.fx_fee_value, a.short_enabled, a.short_margin_pct,
                           a.borrow_fee_pct, a.short_stop_pct, a.max_short_pct)


def list_accounts(s: Session) -> list[Account]:
    """Every account but the hidden REPLAY ones."""
    return list(s.scalars(select(Account).where(Account.kind != "REPLAY").order_by(Account.id)))


def require_investing(s: Session, account_id: int, what: str) -> Account:
    """The account, or ValueError when it is a day-trading or replay account."""
    acc = get_account(s, account_id)
    if acc.kind != "INVESTING":
        raise ValueError(f"{what} is not available for a day-trading account")
    return acc


def day_settings(s: Session, account_id: int) -> DaySettings:
    row = s.get(DayAccountSettings, account_id)
    if row is None:
        raise LookupError(f"account {account_id} has no day settings")
    return DaySettings(*(getattr(row, f) for f in DaySettings.__dataclass_fields__))


def _clean_day(values: dict, current: dict | None = None) -> dict:
    """Validate and normalize day-setting values (only the keys given)."""
    out = dict(values)
    for k in _DAY_DECIMALS:
        if k in out:
            out[k] = _parse_decimal(k, out[k])
    for k in _DAY_INTS:
        if k in out and (isinstance(out[k], bool) or not isinstance(out[k], int)
                         or out[k] < 1):
            raise ValueError(f"{k} must be a whole number of at least 1")
    for k in _DAY_BOOLS:
        if k in out and not isinstance(out[k], bool):
            raise ValueError(f"{k} must be true or false")
    if "max_daily_loss_kind" in out and out["max_daily_loss_kind"] not in ("CAD", "PCT"):
        raise ValueError("max_daily_loss_kind must be CAD or PCT")
    if "max_daily_loss_value" in out and out["max_daily_loss_value"] <= _ZERO:
        raise ValueError("max_daily_loss_value must be greater than 0")
    eff = {**(current or {}), **out}
    if (eff.get("max_daily_loss_kind") == "PCT" and eff.get("max_daily_loss_value") is not None
            and eff["max_daily_loss_value"] > _HUNDRED):
        raise ValueError("max_daily_loss_value can be at most 100 for a percentage")
    if "max_position_pct" in out and not _ZERO < out["max_position_pct"] <= _HUNDRED:
        raise ValueError("max_position_pct must be in (0, 100]")
    if "slippage_pct" in out and not _ZERO <= out["slippage_pct"] < _HUNDRED:
        raise ValueError("slippage_pct must be in [0, 100)")
    if "no_buys_after" in out and not _HHMM.fullmatch(str(out["no_buys_after"])):
        raise ValueError("no_buys_after must be a time like 15:30")
    return out


def _next_session(today: date) -> date:
    d = today + timedelta(days=1)
    while not is_run_day(d):
        d += timedelta(days=1)
    return d


def update_day_settings(s: Session, account_id: int, *, today: date, **changes) -> DaySettings:
    """Change a day account's settings. A change to sell_at_close takes effect at the next
    close: sell_at_close_from becomes the next session date after `today`. Flushes."""
    unknown = set(changes) - set(_DAY_DEFAULTS)
    if unknown:
        raise ValueError(f"unknown day setting: {min(unknown)}")
    row = s.get(DayAccountSettings, account_id)
    if row is None:
        raise LookupError(f"account {account_id} has no day settings")
    clean = _clean_day(changes, {k: getattr(row, k) for k in _DAY_DEFAULTS})
    if "sell_at_close" in clean and clean["sell_at_close"] != row.sell_at_close:
        row.sell_at_close_from = _next_session(today)
    for k, v in clean.items():
        setattr(row, k, v)
    s.flush()
    return day_settings(s, account_id)


def _clean_name(s: Session, name, exclude_id: int | None = None) -> str:
    name = str(name).strip()
    if not name:
        raise ValueError("name must not be empty")
    other = s.scalar(select(Account).where(Account.name == name))
    if other is not None and other.id != exclude_id:
        raise AccountNameTaken(f"an account named {name!r} already exists")
    return name


def _validate(values: dict) -> None:
    """Validate a complete settings dict (decimals already parsed)."""
    if not _ZERO < values["risk_pct"] <= _HUNDRED:
        raise ValueError("risk_pct must be in (0, 100]")
    if not _ZERO < values["concentration_pct"] <= _HUNDRED:
        raise ValueError("concentration_pct must be in (0, 100]")
    if not _ZERO < values["stop_pct"] < _HUNDRED:
        raise ValueError("stop_pct must be in (0, 100)")
    if values["commission_per_trade"] < _ZERO:
        raise ValueError("commission_per_trade must be >= 0")
    if not _ZERO <= values["short_margin_pct"] <= 300:
        raise ValueError("short_margin_pct must be in [0, 300]")
    if not _ZERO <= values["borrow_fee_pct"] < _HUNDRED:
        raise ValueError("borrow_fee_pct must be in [0, 100)")
    if not _ZERO < values["short_stop_pct"] < _HUNDRED:
        raise ValueError("short_stop_pct must be in (0, 100)")
    cap = values.get("max_short_pct")
    if cap is not None and not _ZERO < cap <= _HUNDRED:
        raise ValueError("max_short_pct must be in (0, 100]")
    kind, fee = values["fx_fee_kind"], values["fx_fee_value"]
    if kind == "PCT":
        if not _ZERO <= fee < _HUNDRED:
            raise ValueError("fx_fee_value must be in [0, 100) for a PCT fee")
    elif kind == "FIXED":
        if fee < _ZERO:
            raise ValueError("fx_fee_value must be >= 0 for a FIXED fee")
    else:
        raise ValueError("fx_fee_kind must be PCT or FIXED")


def _parse_decimal(key: str, val) -> Decimal:
    try:
        d = Decimal(str(val))
    except InvalidOperation as e:
        raise ValueError(f"invalid value for {key}: {val!r}") from e
    if not d.is_finite():
        raise ValueError(f"invalid value for {key}: {val!r}")
    return d


def update_account(s: Session, account_id: int, **changes) -> Account:
    acc = get_account(s, account_id)
    unknown = set(changes) - _EDITABLE
    if unknown:
        raise ValueError(f"unknown account field: {min(unknown)}")
    parsed = {k: _parse_decimal(k, changes[k]) for k in _DECIMAL_FIELDS if k in changes}
    merged = {k: getattr(acc, k) for k in (*_DECIMAL_FIELDS, "fx_fee_kind", "max_short_pct")} | parsed
    if "max_short_pct" in changes:
        cap = changes["max_short_pct"]
        merged["max_short_pct"] = None if cap is None else _parse_decimal("max_short_pct", cap)
    if "fx_fee_kind" in changes:
        merged["fx_fee_kind"] = changes["fx_fee_kind"]
    _validate(merged)
    stocks = clean_stock_setting(s, acc, {k: changes[k] for k in _STOCK_FIELDS if k in changes})
    if "name" in changes:
        acc.name = _clean_name(s, changes["name"], exclude_id=acc.id)
    if "platform" in changes:
        acc.platform = str(changes["platform"])
    if "auto_trade" in changes:
        if not isinstance(changes["auto_trade"], bool):
            raise ValueError("auto_trade must be true or false")
        acc.auto_trade = changes["auto_trade"]
    if "short_enabled" in changes:
        if not isinstance(changes["short_enabled"], bool):
            raise ValueError("short_enabled must be true or false")
        acc.short_enabled = changes["short_enabled"]
    for k, v in (merged | stocks).items():
        setattr(acc, k, v)
    s.flush()
    return acc


def set_account_strategies(s: Session, account_id: int, strategy_ids: list[int]) -> None:
    acc = get_account(s, account_id)
    want = "DAY" if acc.kind in ("DAY", "REPLAY") else "INVESTING"
    for sid in set(strategy_ids):
        st = s.get(Strategy, sid)
        if st is None or st.kind == want:
            continue
        if want == "DAY":
            raise ValueError(f"{st.name} is an investment strategy")
        raise ValueError(f"{st.name} is a day-trading strategy")
    s.execute(delete(AccountStrategy).where(AccountStrategy.account_id == account_id))
    for sid in set(strategy_ids):
        s.add(AccountStrategy(account_id=account_id, strategy_id=sid))
    s.flush()


def account_strategy_ids(s: Session, account_id: int) -> set[int]:
    return set(s.scalars(
        select(AccountStrategy.strategy_id).where(AccountStrategy.account_id == account_id)
    ))


def _column_default(field: str):
    """The Python-side default of an Account column (None when it has none)."""
    d = Account.__table__.c[field].default
    if d is None:
        return None
    return d.arg(None) if d.is_callable else d.arg


def new_account_defaults(s: Session, kind: str) -> dict:
    """What `create_account` gives a new account of this kind: `account` (Account column
    values), `strategy_ids` and `day_settings` (None for INVESTING).

    Account 1's sizing, stop, fees and short margin settings are the template (column
    defaults without it); a DAY or REPLAY account's risk per trade starts at 0.5%. Stocks:
    INVESTING (and REPLAY) start with every watchlist and the scan off; DAY with no watchlists
    and the morning scan on in the US. INVESTING accounts start with the RSI strategy."""
    if kind not in ("INVESTING", "DAY", "REPLAY"):
        raise ValueError("kind must be INVESTING, DAY or REPLAY")
    fields = (*_DECIMAL_FIELDS, "fx_fee_kind", "auto_trade", "short_enabled", "max_short_pct",
              *_STOCK_FIELDS)
    account = {k: _column_default(k) for k in fields}
    template = s.get(Account, 1)
    if template is not None:
        account |= {k: getattr(template, k) for k in (*_DECIMAL_FIELDS, "fx_fee_kind")}
    if kind != "INVESTING":
        account["risk_pct"] = Decimal("0.5")
    account |= ({"scan_on": True, "scan_markets": ["US"]} if kind == "DAY"
                else {"watchlists_all": True})
    rsi = s.scalar(select(Strategy.id).where(Strategy.name == RSI_STRATEGY_NAME))
    return {"account": account,
            "strategy_ids": [rsi] if rsi is not None and kind == "INVESTING" else [],
            "day_settings": None if kind == "INVESTING" else dict(_DAY_DEFAULTS)}


def create_account(s: Session, name: str, platform: str = "",
                   starting_cash_cad: Decimal | None = None,
                   on: date | None = None, kind: str = "INVESTING",
                   day_settings: dict | None = None) -> Account:
    """New account with `new_account_defaults` for its kind; optional starting deposit.

    A DAY or REPLAY account's day settings are the defaults, then `day_settings` (callers
    creating a DAY account for a day strategy set the strategy's markets afterwards)."""
    if kind not in ("INVESTING", "DAY", "REPLAY"):
        raise ValueError("kind must be INVESTING, DAY or REPLAY")
    if kind == "INVESTING" and day_settings:
        raise ValueError("day settings are only for day-trading accounts")
    name = _clean_name(s, name)
    extra = _clean_day(day_settings or {}, _DAY_DEFAULTS) if kind != "INVESTING" else {}
    if set(extra) - set(_DAY_DEFAULTS):
        raise ValueError(f"unknown day setting: {min(set(extra) - set(_DAY_DEFAULTS))}")
    defaults = new_account_defaults(s, kind)
    acc = Account(name=name, platform=platform, kind=kind, **defaults["account"])
    s.add(acc)
    s.flush()
    if defaults["day_settings"] is not None:
        s.add(DayAccountSettings(account_id=acc.id, **{**defaults["day_settings"], **extra}))
    for strategy_id in defaults["strategy_ids"]:
        s.add(AccountStrategy(account_id=acc.id, strategy_id=strategy_id))
    if starting_cash_cad is not None:
        s.add(CashEntry(account_id=acc.id, date=on or date.today(), currency="CAD",
                        amount=cash(starting_cash_cad), kind="DEPOSIT",
                        note="Starting paper cash"))
    s.flush()
    return acc


def delete_account(s: Session, account_id: int) -> None:
    """Delete an account and everything in its ledger. Refuses to delete the last account
    (hidden REPLAY accounts don't count, and a REPLAY account can always be deleted).

    Sell signals for its positions go too (signals are global, but a sell signal only
    concerns the position it would close)."""
    acc = get_account(s, account_id)
    if acc.kind != "REPLAY" and s.scalar(select(Account.id).where(
            Account.id != account_id, Account.kind != "REPLAY").limit(1)) is None:
        raise ValueError("can't delete the only account")
    # Day-trading rows (orders reference positions and trades, so before those).
    s.execute(delete(DayOrder).where(DayOrder.account_id == account_id))
    s.execute(delete(DayEvent).where(DayEvent.account_id == account_id))
    s.execute(delete(DayReplay).where(DayReplay.account_id == account_id))
    # Plans first: their steps reference orders (and orders reference steps).
    plan_ids = select(HoldingPlan.id).where(HoldingPlan.account_id == account_id)
    step_ids = select(PlanStep.id).where(PlanStep.plan_id.in_(plan_ids))
    s.execute(update(Order).where(Order.plan_step_id.in_(step_ids)).values(plan_step_id=None))
    for model in (PlanEvent, PlanReview, PlanStep, PlanExit):
        s.execute(delete(model).where(model.plan_id.in_(plan_ids)))
    s.execute(delete(HoldingPlan).where(HoldingPlan.account_id == account_id))
    pos_ids = select(Position.id).where(Position.account_id == account_id)
    sell_ids = select(Signal.id).where(Signal.position_id.in_(pos_ids))
    s.execute(delete(SignalAction).where(
        (SignalAction.account_id == account_id) | SignalAction.signal_id.in_(sell_ids)))
    s.execute(delete(Order).where(Order.account_id == account_id))
    s.execute(update(Order).where(Order.signal_id.in_(sell_ids)).values(signal_id=None))
    s.execute(delete(Signal).where(Signal.id.in_(sell_ids)))
    s.execute(delete(CashEntry).where(CashEntry.account_id == account_id))
    s.execute(delete(Trade).where(Trade.position_id.in_(pos_ids)))
    s.execute(delete(Position).where(Position.account_id == account_id))
    for model in (AccountSnapshot, AccountFlow, AccountStrategy, DayAccountSettings):
        s.execute(delete(model).where(model.account_id == account_id))
    s.execute(delete(Account).where(Account.id == account_id))
    s.flush()


def unique_account_name(s: Session, base: str) -> str:
    """`base`, else "base 2", "base 3"... whichever is free."""
    name, n = base, 1
    while s.scalar(select(Account.id).where(Account.name == name)) is not None:
        n += 1
        name = f"{base} {n}"
    return name
