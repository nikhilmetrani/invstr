from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.models import CashEntry
from invstr.money import cash

CURRENCIES = ("CAD", "USD")


class InsufficientCash(Exception):
    pass


def deposit(s: Session, amount_cad: Decimal, on: date, note: str = "") -> CashEntry:
    if amount_cad <= 0:
        raise ValueError("deposit must be positive")
    e = CashEntry(date=on, currency="CAD", amount=cash(amount_cad), kind="DEPOSIT", note=note)
    s.add(e)
    s.flush()
    return e


def balances(s: Session, as_of: date | None = None) -> dict[str, Decimal]:
    q = select(CashEntry.currency, CashEntry.amount)
    if as_of is not None:
        q = q.where(CashEntry.date <= as_of)
    out = {c: Decimal("0.00") for c in CURRENCIES}
    for ccy, amt in s.execute(q):
        out[ccy] = out.get(ccy, Decimal("0.00")) + amt
    return {c: cash(v) for c, v in out.items()}


def spendable(s: Session, on: date) -> dict[str, Decimal]:
    """Cash a fill or commission dated `on` may use, per currency.

    The lower of the balance as of `on` and the all-time balance: a replayed day must
    neither use cash that only arrives later nor spend cash a later-dated entry (say a
    manual convert made during an outage) already relies on.
    """
    as_of, total = balances(s, as_of=on), balances(s)
    return {c: min(as_of[c], total[c]) for c in CURRENCIES}


def cad_cost_of_usd(usd: Decimal, rate: Decimal, charge_pct: Decimal) -> Decimal:
    return cash(usd * rate * (1 + charge_pct / 100))


def convert(
    s: Session,
    *,
    from_ccy: str,
    to_ccy: str,
    amount: Decimal,
    amount_is: Literal["from", "to"],
    rate: Decimal,
    charge_pct: Decimal,
    on: date,
    note: str = "",
) -> list[CashEntry]:
    if {from_ccy, to_ccy} != set(CURRENCIES):
        raise ValueError("convert requires one CAD and one USD side")
    if amount <= 0:
        raise ValueError("amount must be positive")
    usd_is_from = from_ccy == "USD"
    # Work out both sides; rate is CAD per 1 USD.
    if usd_is_from:
        if amount_is == "from":
            usd, cad_amt = amount, cash(amount * rate)
        else:
            cad_amt = amount
            usd = cash(amount / rate)
    else:
        if amount_is == "to":
            usd, cad_amt = amount, cash(amount * rate)
        else:
            cad_amt = amount
            usd = cash(amount / rate)
    usd = cash(usd)
    charge = cash(cad_amt * charge_pct / 100)
    from_amt, to_amt = (usd, cad_amt) if usd_is_from else (cad_amt, usd)

    # Net effect on each currency, including the charge (debited in CAD).
    delta = {"CAD": Decimal(0), "USD": Decimal(0)}
    delta[from_ccy] -= from_amt
    delta[to_ccy] += to_amt
    delta["CAD"] -= charge
    bal = balances(s)
    for ccy in CURRENCIES:
        if bal[ccy] + delta[ccy] < 0:
            raise InsufficientCash(f"insufficient {ccy}: have {bal[ccy]}, need {-delta[ccy]}")

    entries = [
        CashEntry(date=on, currency=from_ccy, amount=-from_amt, kind="FX_CONVERT", note=note),
        CashEntry(date=on, currency=to_ccy, amount=to_amt, kind="FX_CONVERT", note=note),
        CashEntry(date=on, currency="CAD", amount=-charge, kind="FX_CHARGE", note=note),
    ]
    s.add_all(entries)
    s.flush()
    return entries


def fx_charges_total(s: Session) -> Decimal:
    q = select(CashEntry.amount).where(CashEntry.kind == "FX_CHARGE")
    return cash(-sum((a for (a,) in s.execute(q)), Decimal(0)))


def net_deposits_cad(s: Session, as_of: date) -> Decimal:
    q = select(CashEntry.amount).where(
        CashEntry.kind == "DEPOSIT", CashEntry.currency == "CAD", CashEntry.date <= as_of
    )
    return cash(sum((a for (a,) in s.execute(q)), Decimal(0)))
