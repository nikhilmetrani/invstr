from dataclasses import dataclass, fields
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from invstr.models import SettingKV

THEMES = {"auto", "light", "dark"}


@dataclass
class AppSettings:
    relogin_weekday: int = 6  # Sunday
    starting_cash_cad: Decimal = Decimal(100000)
    theme: str = "auto"


_FIELD_TYPES = {f.name: f.type for f in fields(AppSettings)}


def _parse(name: str, raw):
    kind = _FIELD_TYPES[name]
    return raw if kind is str else (int(raw) if kind is int else Decimal(str(raw)))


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
            val = _parse(key, val)
        except (InvalidOperation, ValueError) as e:
            raise ValueError(f"invalid value for {key}: {val!r}") from e
        if key == "theme" and val not in THEMES:
            raise ValueError("theme must be one of auto, light, dark")
        changes[key] = val
    for key, val in changes.items():
        row = s.get(SettingKV, key)
        if row is None:
            s.add(SettingKV(key=key, value=str(val)))
        else:
            row.value = str(val)
    s.commit()
    return get_app_settings(s)
