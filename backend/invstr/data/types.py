from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol


class SourceUnavailable(Exception):
    """A data source could not be reached or returned unusable data."""


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    adj_close: float
    volume: int


@dataclass(frozen=True)
class SymbolRef:
    ticker: str
    currency: str
    exchange: str = ""
    con_id: int | None = None


class BarSource(Protocol):
    name: str

    def fetch_bars(self, ref: SymbolRef, start: date, end: date) -> list[Bar]: ...

    def fetch_usd_cad(self, start: date, end: date) -> dict[date, Decimal]: ...
