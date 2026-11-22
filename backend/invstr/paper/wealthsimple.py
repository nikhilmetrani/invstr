"""Wealthsimple activities export -> holdings and cash per Wealthsimple account.

The export is a history, not a snapshot. Holdings are rebuilt by adding up trades:
- `Trade` rows: `quantity` shares at `unit_price`, both in the row's `currency` (the account's
  cash currency). A trade whose description carries "FX Rate: x" was a USD-listed stock bought
  or sold through a conversion, so the holding is USD and its cost is `unit_price / x`.
  Sell quantities may be written positive or negative; only the size is used.
- Cash is the sum of `net_cash_amount` per currency (deposits, transfers, trades, dividends...).
Only what is in the file is counted: an export that starts after the account opened gives
incomplete holdings and cash, which the import screen says.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from invstr.money import cash, px
from invstr.paper.imports import ImportRow, normalize_listing

REQUIRED = {"account_id", "account_name", "activity_type", "activity_sub_type", "description",
            "symbol", "currency", "quantity", "unit_price", "net_cash_amount"}
FX_RATE = re.compile(r"FX Rate:\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
ZERO = Decimal(0)


@dataclass
class WsAccount:
    key: str  # Wealthsimple account id without its CAD/USD suffix
    label: str  # "TFSA (…6705)"
    name: str = ""  # Wealthsimple's account_name, e.g. "TFSA"
    rows: list[ImportRow] = field(default_factory=list)
    cash: dict[str, Decimal] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


REF_PREFIX = "wealthsimple:"
_CCY_SUFFIX = re.compile(r"^(.+?)(CAD|USD)$")


def account_key(account_id: str) -> str:
    """One paper account per Wealthsimple account: its CAD and USD sides ("…CAD"/"…USD") merge."""
    m = _CCY_SUFFIX.match(account_id)
    return m.group(1) if m else account_id


def ref_of(key: str) -> str:
    return REF_PREFIX + key


def _header(text: str) -> list[str]:
    first = next(csv.reader(io.StringIO(text.lstrip("﻿"))), [])
    return [h.strip().lower() for h in first]


def is_activities_csv(text: str) -> bool:
    return REQUIRED <= set(_header(text))


def _num(v: str, line: int, what: str) -> Decimal:
    try:
        d = Decimal(v.strip() or "0")
        if not d.is_finite():
            raise InvalidOperation
        return d
    except InvalidOperation:
        raise ValueError(f"line {line}: {what} must be a number") from None


class _Holding:
    def __init__(self) -> None:
        self.shares = ZERO
        self.cost = ZERO  # total cost in the holding's currency


def parse_activities(text: str) -> list[WsAccount]:
    if not is_activities_csv(text):
        raise ValueError("not a Wealthsimple activities export")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    reader.fieldnames = [h.strip().lower() for h in reader.fieldnames or []]

    names: dict[str, str] = {}
    cash_by: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    holdings: dict[str, dict[tuple[str, str], _Holding]] = defaultdict(dict)
    oversold: dict[str, set[str]] = defaultdict(set)
    other: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    exchanges: dict[str, dict[tuple[str, str], str]] = defaultdict(dict)

    for n, r in enumerate(reader, start=2):
        r = {k: (v or "").strip() for k, v in r.items() if k}
        acct = account_key(r["account_id"])
        if not acct:
            continue
        names.setdefault(acct, r["account_name"] or r.get("account_type", "") or "Account")
        ccy = r["currency"].upper()
        net = _num(r["net_cash_amount"], n, "net_cash_amount")
        if ccy in ("CAD", "USD"):
            cash_by[acct][ccy] += net
        elif net:
            other[acct][f"{ccy} cash"] += 1

        kind, sub = r["activity_type"], r["activity_sub_type"].upper()
        if kind != "Trade" or sub not in ("BUY", "SELL"):
            if kind not in ("MoneyMovement", "Trade"):
                other[acct][kind or "Other"] += 1
            elif kind == "Trade":
                other[acct][f"Trade {sub or '?'}"] += 1
            continue
        # "CNQ.TO" -> CNQ on the TSX in CAD, so it merges with rows written "CNQ".
        ticker, exch, listed = normalize_listing(r["symbol"], "", "")
        qty = abs(_num(r["quantity"], n, "quantity"))
        price = _num(r["unit_price"], n, "unit_price")
        m = FX_RATE.search(r["description"])
        rate = Decimal(m.group(1)) if m else None
        if rate is not None and rate <= 0:
            raise ValueError(f"line {n}: FX rate must be positive")
        if listed == "CAD":  # a Canadian listing named by its suffix
            hold_ccy = "CAD"
            if ccy == "USD" and rate is not None:
                price = price * rate  # bought from USD cash through a conversion
        elif rate is not None:
            hold_ccy, price = "USD", price / rate
        else:
            hold_ccy = ccy
        if exch:
            exchanges[acct][(ticker, hold_ccy)] = exch
        h = holdings[acct].setdefault((ticker, hold_ccy), _Holding())
        if sub == "BUY":
            h.shares += qty
            h.cost += qty * price
        elif qty > h.shares:
            oversold[acct].add(ticker)
            h.shares, h.cost = ZERO, ZERO
        else:
            h.cost -= h.cost * qty / h.shares if h.shares else ZERO
            h.shares -= qty

    out = []
    for acct in names.keys() | holdings.keys():
        name = names.get(acct, "Account")
        a = WsAccount(key=acct, label=f"{name} (…{acct[-4:]})", name=name)
        a.cash = {c: cash(cash_by[acct].get(c, ZERO)) for c in ("CAD", "USD")}
        for (ticker, ccy), h in sorted(holdings[acct].items()):
            if h.shares > 0:
                a.rows.append(ImportRow(ticker, exchanges[acct].get((ticker, ccy), ""), ccy,
                                        h.shares, px(h.cost / h.shares)))
        for t in sorted(oversold[acct]):
            a.notes.append(f"{t}: more shares sold than bought in this file; it was bought earlier, "
                           "so export the full history or add it by hand")
        for k, count in sorted(other[acct].items()):
            a.notes.append(f"{k}: {count} {'row' if count == 1 else 'rows'} counted in cash only")
        out.append(a)
    return sorted(out, key=lambda a: a.label)
