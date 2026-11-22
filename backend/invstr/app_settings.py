from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from invstr.models import SettingKV


@dataclass
class AppSettings:
    risk_pct: Decimal = Decimal("1.0")
    concentration_pct: Decimal = Decimal("10.0")
    stop_pct: Decimal = Decimal(10)
    fx_charge_pct: Decimal = Decimal("1.5")
    commission_per_trade: Decimal = Decimal(0)
    starting_cash_cad: Decimal = Decimal(100000)
    relogin_weekday: int = field(default=6)  # Sunday


_FIELD_TYPES = {f.name: f.type for f in fields(AppSettings)}


def _parse(name: str, raw: str):
    return int(raw) if _FIELD_TYPES[name] is int else Decimal(raw)


def get_app_settings(s: Session) -> AppSettings:
    values = {}
    for row in s.query(SettingKV).filter(SettingKV.key.in_(list(_FIELD_TYPES))):
        values[row.key] = _parse(row.key, row.value)
    return AppSettings(**values)


def update_app_settings(s: Session, **changes) -> AppSettings:
    for key, val in changes.items():
        if key not in _FIELD_TYPES:
            raise ValueError(f"unknown setting: {key}")
        try:
            val = int(val) if _FIELD_TYPES[key] is int else Decimal(str(val))
        except (InvalidOperation, ValueError) as e:
            raise ValueError(f"invalid value for {key}: {val!r}") from e
        if key in ("risk_pct", "concentration_pct") and not (Decimal(0) < val <= Decimal(100)):
            raise ValueError(f"{key} must be in (0, 100]")
        changes[key] = val
    for key, val in changes.items():
        row = s.get(SettingKV, key)
        if row is None:
            s.add(SettingKV(key=key, value=str(val)))
        else:
            row.value = str(val)
    s.commit()
    return get_app_settings(s)
