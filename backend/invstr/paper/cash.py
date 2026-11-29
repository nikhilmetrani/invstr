from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.direction import short_margin
from invstr.fees import FxFee, cad_needed_for_usd, fee_cad
from invstr.models import AccountFlow, CashEntry, Order, Position, Symbol
from invstr.money import cash

CURRENCIES = ("CAD", "USD")


class InsufficientCash(Exception):
    pass


def deposit(s: Session, amount: Decimal, on: date, note: str = "", *,
            account_id: int, currency: str = "CAD") -> CashEntry:
    if currency not in CURRENCIES:
        raise ValueError(f"unknown currency {currency}")
    if amount <= 0:
        raise ValueError("deposit must be positive")
    e = CashEntry(account_id=account_id, date=on, currency=currency, amount=cash(amount),
                  kind="DEPOSIT", note=note)
    s.add(e)
    s.flush()
    return e


def withdraw(s: Session, currency: str, amount: Decimal, on: date, note: str = "", *,
             account_id: int) -> CashEntry:
    if currency not in CURRENCIES:
        raise ValueError(f"unknown currency {currency}")
    if amount <= 0:
        raise ValueError("withdrawal must be positive")
    amount = cash(amount)
    have = balances(s, account_id=account_id)[currency] - locked_collateral(
        s, account_id=account_id).get(currency, Decimal("0.00"))
    if have - amount < 0:
        raise InsufficientCash(f"insufficient {currency}: have {have}, need {amount}")
    e = CashEntry(account_id=account_id, date=on, currency=currency, amount=-amount,
                  kind="WITHDRAWAL", note=note)
    s.add(e)
    s.flush()
    return e


def balances(s: Session, as_of: date | None = None, *, account_id: int) -> dict[str, Decimal]:
    q = select(CashEntry.currency, CashEntry.amount).where(CashEntry.account_id == account_id)
    if as_of is not None:
        q = q.where(CashEntry.date <= as_of)
    out = {c: Decimal("0.00") for c in CURRENCIES}
    for ccy, amt in s.execute(q):
        out[ccy] = out.get(ccy, Decimal("0.00")) + amt
    return {c: cash(v) for c, v in out.items()}


def locked_collateral(s: Session, *, account_id: int) -> dict[str, Decimal]:
    """Collateral held by the account's OPEN short positions, per currency of the stock."""
    out = {c: Decimal("0.00") for c in CURRENCIES}
    rows = s.execute(
        select(Position.collateral, Symbol.currency)
        .join(Symbol, Symbol.id == Position.symbol_id)
        .where(Position.account_id == account_id, Position.status == "OPEN",
               Position.direction == "SHORT")
    )
    for collateral, ccy in rows:
        out[ccy] += collateral or Decimal("0.00")
    return {c: cash(v) for c, v in out.items()}


def spendable(s: Session, on: date, *, account_id: int) -> dict[str, Decimal]:
    """Cash a fill or commission dated `on` may use, per currency.

    The lower of the balance as of `on` and the all-time balance: a replayed day must
    neither use cash that only arrives later nor spend cash a later-dated entry (say a
    manual convert made during an outage) already relies on.

    Collateral locked by open shorts (current state, not as of `on`) is subtracted.
    """
    as_of = balances(s, as_of=on, account_id=account_id)
    total = balances(s, account_id=account_id)
    locked = locked_collateral(s, account_id=account_id)
    return {c: min(as_of[c], total[c]) - locked[c] for c in CURRENCIES}


def reserved(s: Session, *, account_id: int) -> dict[str, Decimal]:
    """Cash tied up by PENDING LIMIT BUY orders (limit cost plus commission) and PENDING
    LIMIT SHORT orders (margin on the limit plus commission), per currency."""
    settings = account_settings(s, account_id)
    commission = cash(settings.commission_per_trade)
    out = {c: Decimal("0.00") for c in CURRENCIES}
    rows = s.execute(
        select(Order.side, Order.shares, Order.limit_price, Symbol.currency)
        .join(Symbol, Symbol.id == Order.symbol_id)
        .where(Order.account_id == account_id, Order.status == "PENDING",
               Order.side.in_(("BUY", "SHORT")), Order.order_type == "LIMIT")
    )
    for side, shares, limit_price, ccy in rows:
        if side == "SHORT":
            out[ccy] += short_margin(limit_price, shares, settings.short_margin_pct) + commission
        else:
            out[ccy] += cash(shares * limit_price) + commission
    return out


def convert(
    s: Session,
    *,
    account_id: int,
    from_ccy: str,
    to_ccy: str,
    amount: Decimal,
    amount_is: Literal["from", "to"],
    rate: Decimal,
    fee: FxFee,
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
    charge = fee_cad(fee, cad_amt)
    from_amt, to_amt = (usd, cad_amt) if usd_is_from else (cad_amt, usd)

    # Net effect on each currency, including the charge (debited in CAD).
    delta = {"CAD": Decimal(0), "USD": Decimal(0)}
    delta[from_ccy] -= from_amt
    delta[to_ccy] += to_amt
    delta["CAD"] -= charge
    bal = balances(s, account_id=account_id)
    locked = locked_collateral(s, account_id=account_id)
    for ccy in CURRENCIES:
        free = bal[ccy] - locked[ccy]
        if free + delta[ccy] < 0:
            raise InsufficientCash(f"insufficient {ccy}: have {free}, need {-delta[ccy]}")

    entries = [
        CashEntry(account_id=account_id, date=on, currency=from_ccy, amount=-from_amt, kind="FX_CONVERT", note=note),
        CashEntry(account_id=account_id, date=on, currency=to_ccy, amount=to_amt, kind="FX_CONVERT", note=note),
    ]
    if charge > 0:  # a zero fee (PCT 0 or FIXED 0) leaves no FX_CHARGE row
        entries.append(CashEntry(account_id=account_id, date=on, currency="CAD", amount=-charge,
                                 kind="FX_CHARGE", note=note))
    s.add_all(entries)
    s.flush()
    return entries


def book_buy_cash(s: Session, *, account_id: int, trade_id: int, currency: str, cost: Decimal,
                  commission: Decimal, bal: dict[str, Decimal], rate: Decimal, fee: FxFee,
                  on: date) -> None:
    """Book a buy's cash: the cost and commission in the stock's currency. For a USD buy,
    first convert the USD shortfall from CAD (with the FX fee); `bal` is the spendable cash
    the fill was sized against. Flushes."""
    if currency == "USD":
        shortfall = cost + commission - bal["USD"]
        if shortfall > 0:
            # Guaranteed by the fill's sizing; re-checked against spendable CAD first.
            if bal["CAD"] - cad_needed_for_usd(shortfall, rate, fee) < 0:
                raise InsufficientCash(f"shortfall conversion for trade {trade_id} unaffordable")
            for e in convert(s, account_id=account_id, from_ccy="CAD", to_ccy="USD",
                             amount=cash(shortfall), amount_is="to", rate=rate, fee=fee,
                             on=on, note=f"auto-convert for trade {trade_id}"):
                e.trade_id = trade_id
    s.add(CashEntry(account_id=account_id, date=on, currency=currency, amount=-cost,
                    kind="BUY", trade_id=trade_id))
    if commission > 0:
        s.add(CashEntry(account_id=account_id, date=on, currency=currency,
                        amount=-commission, kind="COMMISSION", trade_id=trade_id))
    s.flush()


def book_short_cash(s: Session, *, account_id: int, trade_id: int, position_id: int,
                    currency: str, proceeds: Decimal, margin: Decimal, commission: Decimal,
                    bal: dict[str, Decimal], rate: Decimal, fee: FxFee, on: date) -> None:
    """Book a short's cash: the proceeds in, the commission out. For a USD short, first
    convert the USD shortfall of margin plus commission from CAD (with the FX fee), as a
    buy does; `bal` is the spendable cash the fill was sized against. Flushes."""
    if currency == "USD":
        shortfall = margin + commission - bal["USD"]
        if shortfall > 0:
            if bal["CAD"] - cad_needed_for_usd(shortfall, rate, fee) < 0:
                raise InsufficientCash(f"shortfall conversion for trade {trade_id} unaffordable")
            for e in convert(s, account_id=account_id, from_ccy="CAD", to_ccy="USD",
                             amount=cash(shortfall), amount_is="to", rate=rate, fee=fee,
                             on=on, note=f"auto-convert for trade {trade_id}"):
                e.trade_id = trade_id
                e.position_id = position_id
    s.add(CashEntry(account_id=account_id, date=on, currency=currency, amount=proceeds,
                    kind="SHORT", trade_id=trade_id, position_id=position_id))
    if commission > 0:
        s.add(CashEntry(account_id=account_id, date=on, currency=currency,
                        amount=-commission, kind="COMMISSION", trade_id=trade_id,
                        position_id=position_id))
    s.flush()


def fx_charges_total(s: Session, *, account_id: int) -> Decimal:
    q = select(CashEntry.amount).where(CashEntry.account_id == account_id,
                                       CashEntry.kind == "FX_CHARGE")
    return cash(-sum((a for (a,) in s.execute(q)), Decimal(0)))


def net_deposits_cad(s: Session, as_of: date, *, account_id: int) -> Decimal:
    """Deposits minus withdrawals in CAD (USD at the rate on or before the entry), plus imports."""
    from invstr.paper.valuation import fx_on_or_before  # valuation imports this module

    total = Decimal(0)
    q = select(CashEntry.kind, CashEntry.currency, CashEntry.amount, CashEntry.date).where(
        CashEntry.account_id == account_id, CashEntry.date <= as_of,
        CashEntry.kind.in_(("DEPOSIT", "WITHDRAWAL")),
    )
    for kind, ccy, amt, d in s.execute(q):
        if ccy == "USD":
            fx = fx_on_or_before(s, d)
            if fx is None:
                raise RuntimeError("no USD/CAD rate available")
            amt = cash(amt * fx.rate)
        total += amt
    flows = s.scalars(select(AccountFlow.amount_cad).where(
        AccountFlow.account_id == account_id, AccountFlow.date <= as_of))
    total += sum(flows, Decimal(0))
    return cash(total)
