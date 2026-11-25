"""Ready-made holding plans, filled in from the current holding (shares, average cost, last
close). Each template returns a `PlanBody`-shaped dict the editor loads into its form; nothing
is saved until the owner presses Save.

The templates follow the order the plan is meant to be built in: cap first, then the exits,
then how to add.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.data.store import last_close_on_or_before
from invstr.models import Position, Symbol
from invstr.money import cash, px, whole
from invstr.paper.valuation import fx_on_or_before


def _ind(name: str, period: int | None = None) -> dict:
    return {"kind": "indicator", "indicator": name,
            "params": {} if period is None else {"period": period}}


def _rule(left: dict, op: str, right: dict) -> dict:
    return {"left": left, "op": op, "right": right}


# No new 60-day low for 20 days and calmer than the last three months.
STABILIZED = [
    _rule(_ind("days_since_low", 60), "above", {"kind": "number", "value": 20}),
    _rule(_ind("volatility", 20), "below", _ind("volatility", 60)),
]
ACCOUNTING_EXITS = ["Restatement, or the auditor resigns", "Formal regulatory or enforcement action"]


def plan_templates(s: Session, *, account_id: int, symbol_id: int, today: date) -> list[dict]:
    """Templates for this account's holding of the stock: [{key, name, description, body}].
    Empty when there are no open shares or no price to build from."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError(f"symbol {symbol_id} not found")
    held = list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN")))
    shares = sum((p.shares for p in held), Decimal(0))
    bar = last_close_on_or_before(s, symbol_id, today)
    if shares <= 0 or bar is None or bar.close <= 0:
        return []
    if sym.currency == "USD":
        fx = fx_on_or_before(s, today)
        if fx is None:
            return []
        rate = fx.rate
    else:
        rate = Decimal(1)
    close = px(bar.close)
    avg = px(sum((p.shares * p.avg_cost for p in held), Decimal(0)) / shares)
    value = cash(shares * close * rate)
    cost = cash(shares * avg * rate)

    def below_close(price: Decimal) -> str | None:
        p = px(price)
        return str(p) if 0 < p < close else None  # a stop at or above the close would sell now

    def review(days: int, note: str) -> dict:
        return {"on": (today + timedelta(days=days)).isoformat(), "note": note}

    def cad(fraction: str) -> dict:
        return {"amount_kind": "CAD", "amount": str(cash(value * Decimal(fraction)))}

    def part_of_shares(fraction: str) -> dict:
        n = whole(shares * Decimal(fraction))
        return {"amount_kind": "SHARES", "amount": str(n)} if n > 0 else cad(fraction)

    return [
        {
            "key": "hold",
            "name": "Hold with a hard exit",
            "description": "No adding. A loss limit of a quarter of what you paid, a hard exit at "
                           "25% below your average cost, and a quarterly check of your reason "
                           "for owning it.",
            "body": {
                "max_value_cad": str(value), "max_loss_cad": str(cash(cost / 4)),
                "exit_price": below_close(avg * Decimal("0.75")),
                "exits": [{"text": "The reason I bought no longer holds"}],
                "steps": [],
                "reviews": [review(90, "Quarterly check: does my reason for owning it still hold?")],
            },
        },
        {
            "key": "confirmation",
            "name": "Add on confirmation",
            "description": "Add a quarter more once the fall has stopped (no new 60-day low for "
                           "20 days, volatility calming), and another quarter when it closes "
                           "back above its 50-day average. Cap at 1.5× today's value.",
            "body": {
                "max_value_cad": str(cash(value * Decimal("1.5"))),
                "max_loss_cad": str(cash(cost / 4)),
                "exit_price": below_close(close * Decimal("0.8")),
                "exits": [{"text": t} for t in ACCOUNTING_EXITS],
                "steps": [
                    {**part_of_shares("0.25"), "trigger": {"kind": "RULES", "conditions": STABILIZED}},
                    {**part_of_shares("0.25"), "trigger": {"kind": "RULES", "conditions": [
                        _rule(_ind("close"), "crosses_above", _ind("sma", 50))]}},
                ],
                "reviews": [review(90, "Re-test the thesis after the next results")],
            },
        },
        {
            "key": "schedule",
            "name": "Scheduled adds",
            "description": "Add the same amount on three set dates a month apart, whatever the "
                           "price, up to twice today's value. No timing decisions, but it keeps "
                           "buying if the price keeps falling.",
            "body": {
                "max_value_cad": str(cash(value * 2)),
                "max_loss_cad": str(cash(cost * Decimal("0.3"))),
                "exit_price": below_close(close * Decimal("0.7")),
                "exits": [{"text": "The reason I bought no longer holds"}],
                "steps": [{**cad("0.333"), "trigger": {"kind": "DATE",
                                                       "on": (today + timedelta(days=d)).isoformat()}}
                          for d in (30, 60, 90)],
                "reviews": [review(95, "Schedule done: decide whether to keep adding")],
            },
        },
        {
            "key": "events",
            "name": "Add after the news",
            "description": "Add only once the open questions are answered: a quarter when the "
                           "risk is resolved, another after a clean audited annual report. "
                           "Slowest, and may miss a rebound.",
            "body": {
                "max_value_cad": str(cash(value * Decimal("1.5"))),
                "max_loss_cad": str(cash(cost / 4)),
                "exit_price": below_close(close * Decimal("0.75")),
                "exits": [{"text": t} for t in ACCOUNTING_EXITS],
                "steps": [
                    {**cad("0.25"), "trigger": {"kind": "EVENT",
                                                "text": "The open risk is resolved (e.g. scope disclosed)"}},
                    {**cad("0.25"), "trigger": {"kind": "EVENT",
                                                "text": "A clean audited annual report"}},
                ],
                "reviews": [review(90, "Has anything been resolved? Re-test the thesis")],
            },
        },
        {
            "key": "mixed",
            "name": "Half on confirmation, half on news",
            "description": "One add when the fall has stopped, one when the open risk is "
                           "resolved. Cap at 1.5× today's value.",
            "body": {
                "max_value_cad": str(cash(value * Decimal("1.5"))),
                "max_loss_cad": str(cash(cost / 4)),
                "exit_price": below_close(close * Decimal("0.8")),
                "exits": [{"text": t} for t in ACCOUNTING_EXITS],
                "steps": [
                    {**cad("0.25"), "trigger": {"kind": "RULES", "conditions": STABILIZED}},
                    {**cad("0.25"), "trigger": {"kind": "EVENT",
                                                "text": "The open risk is resolved (e.g. scope disclosed)"}},
                ],
                "reviews": [review(90, "Re-test the thesis after the next results")],
            },
        },
    ]
