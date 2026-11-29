"""Seed an account from real holdings: parse, preview, and import (or re-import) a snapshot."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import require_investing
from invstr.data.store import last_close_on_or_before
from invstr.models import AccountFlow, Order, Position, Symbol
from invstr.money import cash as to_cash
from invstr.money import px, qty, qty_str
from invstr.paper.cash import CURRENCIES, balances, deposit, withdraw
from invstr.paper.orders import cancel_order
from invstr.paper.valuation import fx_on_or_before, snapshot

HEADER = ["ticker", "exchange", "currency", "shares", "avg_cost"]
NO_RATE = "no USD/CAD rate available yet; run a daily update first"


class NoRate(ValueError):
    pass


class ShortsOpen(ValueError):
    pass


def has_shorts(s: Session, account_id: int) -> bool:
    """An OPEN short position, or a pending SHORT or COVER order."""
    return s.scalar(select(Position.id).where(
        Position.account_id == account_id, Position.status == "OPEN",
        Position.direction == "SHORT").limit(1)) is not None or s.scalar(
        select(Order.id).where(Order.account_id == account_id, Order.status == "PENDING",
                               Order.side.in_(("SHORT", "COVER"))).limit(1)) is not None


@dataclass
class ImportRow:
    ticker: str
    exchange: str
    currency: str
    shares: Decimal
    avg_cost: Decimal
    symbol_id: int | None = None  # already resolved (typed rows picked from search)


@dataclass
class PreviewRow:
    row: ImportRow
    symbol_id: int | None
    shares: Decimal  # to 4 decimal places
    # FLOORED: the file had more than 4 decimal places, rounded down
    status: Literal["OK", "FLOORED", "UNMATCHED", "INVALID"]
    note: str = ""


def parse_template_csv(text: str) -> list[ImportRow]:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if header is None or sorted(h.strip().lower() for h in header) != sorted(HEADER):
        raise ValueError("CSV header must be ticker,exchange,currency,shares,avg_cost")
    cols = [h.strip().lower() for h in header]
    rows = []
    for n, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        if len(rec) != len(cols):
            raise ValueError(f"line {n}: expected {len(cols)} columns")
        d = dict(zip(cols, (c.strip() for c in rec), strict=True))
        try:
            shares, avg = Decimal(d["shares"]), Decimal(d["avg_cost"])
            if not (shares.is_finite() and avg.is_finite()):
                raise InvalidOperation
        except InvalidOperation:
            raise ValueError(f"line {n}: shares and avg_cost must be numbers") from None
        rows.append(ImportRow(d["ticker"].upper(), d["exchange"], d["currency"].upper(),
                              shares, avg))
    return rows


# Yahoo-style listing suffixes (as in Wealthsimple exports) -> (exchange, currency).
_SUFFIXES = {".TO": ("TSE", "CAD"), ".V": ("VENTURE", "CAD"), ".VN": ("VENTURE", "CAD"),
             ".NE": ("NEO", "CAD"), ".CN": ("CSE", "CAD")}


def normalize_listing(ticker: str, exchange: str, currency: str) -> tuple[str, str, str]:
    """"CNQ.TO" -> ("CNQ", "TSE", "CAD"); a Yahoo class share "RCI-B.TO" -> "RCI.B".

    Tickers without a known suffix are only upper-cased ("RCI.B" stays a class share)."""
    t = ticker.strip().upper()
    for suffix, (exch, ccy) in _SUFFIXES.items():
        if t.endswith(suffix) and len(t) > len(suffix):
            return t[: -len(suffix)].replace("-", "."), exch, ccy
    return t, exchange, currency.upper()


def _fmt(x: Decimal) -> str:
    return format(x.normalize(), "f")


def preview(s: Session, rows: list[ImportRow]) -> list[PreviewRow]:
    out = []
    for r in rows:
        if r.symbol_id is None:  # an already-resolved row keeps its symbol as is
            r = replace(r, **dict(zip(("ticker", "exchange", "currency"),
                                      normalize_listing(r.ticker, r.exchange, r.currency))))
        whole = qty(r.shares)
        if r.currency not in CURRENCIES:
            out.append(PreviewRow(r, None, Decimal(0), "INVALID",
                                  f"currency {r.currency or '?'} not supported"))
            continue
        if whole <= 0:
            out.append(PreviewRow(r, None, Decimal(0), "INVALID", "no shares"))
            continue
        if r.avg_cost <= 0:
            out.append(PreviewRow(r, None, whole, "INVALID", "average cost must be positive"))
            continue
        sid = r.symbol_id if r.symbol_id is not None else s.scalar(select(Symbol.id).where(
            Symbol.ticker == r.ticker.upper(), Symbol.currency == r.currency))
        if sid is None:
            out.append(PreviewRow(r, None, whole, "UNMATCHED", "symbol not found; search for it"))
        elif whole != r.shares:
            out.append(PreviewRow(r, sid, whole, "FLOORED", f"{_fmt(r.shares)} → {qty_str(whole)}"))
        else:
            out.append(PreviewRow(r, sid, whole, "OK", ""))
    return out


def _holdings_cad(s: Session, items: list[tuple[int, int, Decimal]], on: date) -> Decimal:
    """Value of (symbol_id, shares, avg_cost) at the last close <= on, else avg_cost, in CAD."""
    total = Decimal(0)
    fx = None
    for sid, shares, avg in items:
        ccy = s.get(Symbol, sid).currency
        b = last_close_on_or_before(s, sid, on)
        price = px(b.close) if b is not None else avg
        value = shares * price
        if ccy == "USD":
            fx = fx or fx_on_or_before(s, on)
            if fx is None:
                raise NoRate(NO_RATE)
            value *= fx.rate
        total += value
    return to_cash(total)


def is_empty(s: Session, account_id: int) -> bool:
    has_pos = s.scalar(select(Position.id).where(
        Position.account_id == account_id, Position.status == "OPEN").limit(1)) is not None
    return not has_pos and all(v == 0 for v in balances(s, account_id=account_id).values())


def import_snapshot(s: Session, *, account_id: int, rows: list[PreviewRow],
                    cash: dict[str, Decimal], on: date, replace: bool) -> None:
    require_investing(s, account_id, "importing holdings")
    if has_shorts(s, account_id):
        raise ShortsOpen("Cover your shorts first")
    if not is_empty(s, account_id) and not replace:
        raise ValueError("account is not empty; confirm re-import")
    new = [r for r in rows if r.status in ("OK", "FLOORED")]
    for r in new:
        if r.symbol_id is None:
            raise ValueError(f"{r.row.ticker} has no symbol")
    new_items = [(r.symbol_id, r.shares, px(r.row.avg_cost)) for r in new]
    new_value = _holdings_cad(s, new_items, on)
    usd_cash = cash.get("USD", Decimal(0))
    old = list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.status == "OPEN")))
    old_value = _holdings_cad(s, [(p.symbol_id, p.shares, p.avg_cost) for p in old], on)
    if usd_cash > 0 and fx_on_or_before(s, on) is None:
        raise NoRate(NO_RATE)

    for o in list(s.scalars(select(Order).where(Order.account_id == account_id,
                                                Order.status == "PENDING"))):
        cancel_order(s, o.id, account_id=account_id)  # releases its signal, as a manual cancel
        o.note = "cancelled by re-import"
    if old or not is_empty(s, account_id):
        for p in old:
            p.status, p.closed_on = "REPLACED", on
        for ccy, bal in balances(s, account_id=account_id).items():
            if bal > 0:
                withdraw(s, ccy, bal, on, "re-import", account_id=account_id)
        s.add(AccountFlow(account_id=account_id, date=on, amount_cad=-old_value,
                          kind="REIMPORT", note="re-import"))

    for sid, shares, avg in new_items:
        s.add(Position(account_id=account_id, strategy_id=None, symbol_id=sid, shares=shares,
                       avg_cost=avg, stop_price=None, opened_on=on, status="OPEN",
                       source="IMPORT"))
    for ccy in CURRENCIES:
        amt = cash.get(ccy, Decimal(0))
        if amt > 0:
            deposit(s, amt, on, "imported cash", account_id=account_id, currency=ccy)
    s.add(AccountFlow(account_id=account_id, date=on, amount_cad=new_value, kind="IMPORT",
                      note="imported holdings"))
    s.flush()
    fx = fx_on_or_before(s, on)
    if fx is not None:
        snapshot(s, on, fx, account_id=account_id)
