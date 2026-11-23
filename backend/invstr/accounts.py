from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from invstr.models import (
    Account,
    AccountFlow,
    AccountSnapshot,
    AccountStrategy,
    CashEntry,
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
)
_EDITABLE = {"name", "platform", "fx_fee_kind", "auto_trade", *_DECIMAL_FIELDS}


@dataclass
class AccountSettings:
    risk_pct: Decimal
    concentration_pct: Decimal
    stop_pct: Decimal
    commission_per_trade: Decimal
    fx_fee_kind: str
    fx_fee_value: Decimal


def get_account(s: Session, account_id: int) -> Account:
    acc = s.get(Account, account_id)
    if acc is None:
        raise LookupError(f"account {account_id} not found")
    return acc


def account_settings(s: Session, account_id: int) -> AccountSettings:
    a = get_account(s, account_id)
    return AccountSettings(a.risk_pct, a.concentration_pct, a.stop_pct, a.commission_per_trade,
                           a.fx_fee_kind, a.fx_fee_value)


def list_accounts(s: Session) -> list[Account]:
    return list(s.scalars(select(Account).order_by(Account.id)))


def _clean_name(s: Session, name, exclude_id: int | None = None) -> str:
    name = str(name).strip()
    if not name:
        raise ValueError("name must not be empty")
    other = s.scalar(select(Account).where(Account.name == name))
    if other is not None and other.id != exclude_id:
        raise ValueError(f"an account named {name!r} already exists")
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
    merged = {k: getattr(acc, k) for k in (*_DECIMAL_FIELDS, "fx_fee_kind")} | parsed
    if "fx_fee_kind" in changes:
        merged["fx_fee_kind"] = changes["fx_fee_kind"]
    _validate(merged)
    if "name" in changes:
        acc.name = _clean_name(s, changes["name"], exclude_id=acc.id)
    if "platform" in changes:
        acc.platform = str(changes["platform"])
    if "auto_trade" in changes:
        if not isinstance(changes["auto_trade"], bool):
            raise ValueError("auto_trade must be true or false")
        acc.auto_trade = changes["auto_trade"]
    for k, v in merged.items():
        setattr(acc, k, v)
    s.flush()
    return acc


def set_account_strategies(s: Session, account_id: int, strategy_ids: list[int]) -> None:
    get_account(s, account_id)
    s.execute(delete(AccountStrategy).where(AccountStrategy.account_id == account_id))
    for sid in set(strategy_ids):
        s.add(AccountStrategy(account_id=account_id, strategy_id=sid))
    s.flush()


def account_strategy_ids(s: Session, account_id: int) -> set[int]:
    return set(s.scalars(
        select(AccountStrategy.strategy_id).where(AccountStrategy.account_id == account_id)
    ))


def create_account(s: Session, name: str, platform: str = "",
                   starting_cash_cad: Decimal | None = None,
                   on: date | None = None) -> Account:
    """New account with account 1's settings and the RSI strategy; optional starting deposit."""
    name = _clean_name(s, name)
    template = s.get(Account, 1)
    copied = {} if template is None else {
        k: getattr(template, k) for k in (*_DECIMAL_FIELDS, "fx_fee_kind")
    }
    acc = Account(name=name, platform=platform, **copied)
    s.add(acc)
    s.flush()
    rsi = s.scalar(select(Strategy).where(Strategy.name == RSI_STRATEGY_NAME))
    if rsi is not None:
        s.add(AccountStrategy(account_id=acc.id, strategy_id=rsi.id))
    if starting_cash_cad is not None:
        s.add(CashEntry(account_id=acc.id, date=on or date.today(), currency="CAD",
                        amount=cash(starting_cash_cad), kind="DEPOSIT",
                        note="Starting paper cash"))
    s.flush()
    return acc


def delete_account(s: Session, account_id: int) -> None:
    """Delete an account and everything in its ledger. Refuses to delete the last account.

    Sell signals for its positions go too (signals are global, but a sell signal only
    concerns the position it would close)."""
    get_account(s, account_id)
    if s.scalar(select(Account.id).where(Account.id != account_id).limit(1)) is None:
        raise ValueError("can't delete the only account")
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
    for model in (AccountSnapshot, AccountFlow, AccountStrategy):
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
