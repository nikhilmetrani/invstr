"""Order ticket preview, shared by the HTTP route and the MCP tools."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import account_settings
from invstr.api.schemas import borrow_fees_paid, jsonable
from invstr.data.store import last_close_on_or_before
from invstr.direction import DIRECTION_OF, LONG, SHORT, short_margin
from invstr.engine.signals import strategy_stop_pct, suggest
from invstr.fees import fee_cad, fx_fee_of
from invstr.models import HoldingPlan, Position, Signal, Strategy, Symbol
from invstr.money import cash, px, qty_str
from invstr.paper.cash import balances, locked_collateral, reserved
from invstr.paper.orders import (
    SHORTING_OFF,
    OrderRequest,
    max_affordable_shares,
    max_short_shares,
)
from invstr.paper.plans import plan_figures
from invstr.paper.positions import realized_if_closed, released_collateral
from invstr.paper.valuation import account_value, fx_on_or_before
from invstr.services import quotes
from invstr.sizing import Sizing, stop_for

ZERO = Decimal("0.00")


def _holdings(s: Session, account_id: int, symbol_id: int) -> list[dict]:
    rows = s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN").order_by(Position.id))
    out = []
    for p in rows:
        st = s.get(Strategy, p.strategy_id) if p.strategy_id is not None else None
        out.append({"id": p.id, "source": p.source, "direction": p.direction,
                    "strategy_name": st.name if st else None, "shares": p.shares})
    return out


def _entry_sizing(s: Session, req: OrderRequest, basis: Decimal, account_id: int, today: date,
                  default_stop_pct: Decimal,
                  dirn: str) -> tuple[Sizing | None, Decimal | None, bool]:
    """(sizing, effective stop, stop_ignored) for a buy or short ticket.

    The typed stop drives the sizing; NONE sizes from default_stop_pct but sets no
    stop. A PRICE stop on the wrong side of the price (at or above it for a buy, at or
    below it for a short) is ignored, as at fill."""
    typed = None
    if req.stop_mode == "PCT" and req.stop_value is not None:
        typed = stop_for(basis, req.stop_value, dirn)
    elif req.stop_mode == "PRICE":
        typed = px(req.stop_value)
    try:
        sizing = suggest(s, account_id=account_id, symbol_id=req.symbol_id, price=basis,
                         stop_price=typed, today=today, stop_pct=default_stop_pct,
                         direction=dirn)
    except ValueError:
        return None, None, req.stop_mode == "PRICE"
    return sizing, (None if req.stop_mode == "NONE" else sizing.stop_price), False


def _size_warnings(req: OrderRequest, sizing: Sizing, warnings: list[str]) -> None:
    """Risk and concentration warnings; for a short the max shown is the ticket's max, which
    the short cap may lower, and going past the cap warns on its own."""
    if req.shares > min(sizing.by_risk, sizing.by_cap):
        max_shown = sizing.shares if sizing.by_short is not None else min(sizing.by_risk,
                                                                          sizing.by_cap)
        warnings.append(f"over your risk limit (max {qty_str(max_shown)})")
    if req.shares > sizing.by_cap:
        warnings.append("over your concentration limit")
    if sizing.by_short is not None and req.shares > sizing.by_short:
        warnings.append("over the short cap")


def _cash_out(need: Decimal, usd: bool, avail: dict[str, Decimal], rate: Decimal | None,
              fee) -> tuple[Decimal, Decimal, Decimal]:
    """(total CAD, CAD converted, FX fee) to pay `need` in the stock's currency: a USD need
    first uses the USD on hand, the shortfall converts from CAD."""
    if not usd:
        return need, ZERO, ZERO
    from_usd = min(need, avail["USD"])
    shortfall = need - from_usd
    convert_cad = fee_charge = ZERO
    if shortfall > 0:
        convert_cad = cash(shortfall * rate)
        fee_charge = fee_cad(fee, convert_cad)
    return cash(from_usd * rate) + convert_cad + fee_charge, convert_cad, fee_charge


def preview_order(s: Session, account_id: int, req: OrderRequest, *, today: date,
                  now: datetime | None = None) -> dict:
    """What the ticket would cost, and what is wrong with it. Never writes. With `now` (aware),
    a MARKET order is priced from today's latest minute price (stored, or a fresh on-demand
    quote already cached; no network here) instead of the last close.

    Raises LookupError for an unknown symbol and ValueError when it cannot be priced."""
    sym = s.get(Symbol, req.symbol_id)
    if sym is None:
        raise LookupError("symbol not found")
    commission = cash(account_settings(s, account_id).commission_per_trade)
    fee = fx_fee_of(s, account_id)
    bar = last_close_on_or_before(s, sym.id, today)
    last = px(bar.close) if bar is not None else None
    basis = px(req.limit_price) if req.limit_price is not None else last
    source = {"price": str(last) if last is not None else None, "kind": "close", "at": None}
    if req.limit_price is not None:
        source = {"price": str(basis), "kind": "limit", "at": None}
    elif now is not None:
        q = quotes.quote(s, sym.id, now, fetch=False)
        if q["price_kind"] == "minute":
            basis = px(q["price"])
            source = {"price": q["price"], "kind": "minute", "at": q["price_at"]}
    if basis is None:
        raise ValueError("prices are being fetched; try again in a moment")
    usd = sym.currency == "USD"
    fxr = fx_on_or_before(s, today)
    rate = fxr.rate if fxr is not None else None
    if usd and rate is None:
        raise ValueError("no USD/CAD rate available yet")

    held = reserved(s, account_id=account_id)
    locked = locked_collateral(s, account_id=account_id)
    power = {c: v - held[c] - locked[c]
             for c, v in balances(s, as_of=today, account_id=account_id).items()}
    avail = {c: max(v, ZERO) for c, v in power.items()}
    power_cad = power["CAD"] + (cash(power["USD"] * rate) if rate is not None else ZERO)
    to_cad = rate if usd else Decimal(1)

    settings = account_settings(s, account_id)
    est = cash(basis * req.shares)
    warnings: list[str] = []
    suggested = max_shares = stop_price = None
    default_stop = settings.short_stop_pct if req.side == "SHORT" else settings.stop_pct
    if req.signal_id is not None:
        sig = s.get(Signal, req.signal_id)
        if sig is not None:
            default_stop = strategy_stop_pct(s, sig.strategy_id)
    convert_cad = fee_charge = ZERO
    released = ZERO  # collateral a cover frees, in CAD
    extra: dict = {}

    if req.side == "BUY":
        sizing, stop_price, ignored = _entry_sizing(s, req, basis, account_id, today,
                                                    default_stop, LONG)
        if sizing is not None:
            suggested, max_shares = sizing.shares, min(sizing.by_risk, sizing.by_cap)
            _size_warnings(req, sizing, warnings)
        plan = s.scalar(select(HoldingPlan).where(
            HoldingPlan.account_id == account_id, HoldingPlan.symbol_id == sym.id))
        if plan is not None and plan.max_value_cad is not None:
            room = plan_figures(s, plan, today).room_cad
            if room is not None and est * to_cad > room:
                warnings.append(f"over your plan cap (room C${room})")
        if ignored:
            warnings.append("stop is at or above the price; it will be ignored")
        total, convert_cad, fee_charge = _cash_out(est + commission, usd, avail, rate, fee)
        if max_affordable_shares(basis, sym.currency, avail, rate or Decimal(1), fee,
                                 commission) < req.shares:
            warnings.append("not enough cash for all shares")
        if req.order_type == "LIMIT" and last is not None and basis > last:
            warnings.append("limit is above the last close")
    elif req.side == "SHORT":
        if not settings.short_enabled:
            warnings.append(SHORTING_OFF)
        sizing, stop_price, ignored = _entry_sizing(s, req, basis, account_id, today,
                                                    default_stop, SHORT)
        if sizing is not None:
            suggested = max_shares = sizing.shares  # risk, concentration and the short cap
            _size_warnings(req, sizing, warnings)
        if ignored:
            warnings.append("stop is at or below the price; it will be ignored")
        margin = short_margin(basis, req.shares, settings.short_margin_pct)
        total, convert_cad, fee_charge = _cash_out(margin + commission, usd, avail, rate, fee)
        if max_short_shares(basis, sym.currency, avail, rate or Decimal(1), fee, commission,
                            settings.short_margin_pct) < req.shares:
            warnings.append("not enough cash for all shares")
        if req.order_type == "LIMIT" and last is not None and basis < last:
            warnings.append("limit is below the last close")
        loss = (None if stop_price is None
                else cash((stop_price - basis) * req.shares * to_cad))
        value = account_value(s, today, account_id=account_id).total_cad
        loss_pct = (None if loss is None or value <= 0
                    else (loss / value * 100).quantize(Decimal("0.1"), ROUND_HALF_UP))
        extra["short"] = {
            "proceeds": est, "margin": margin,
            "borrow_fee_day": cash(est * settings.borrow_fee_pct / 100 / 365),
            "loss_if_stopped_cad": loss, "loss_if_stopped_pct": loss_pct,
            "buying_power_after_cad": cash(power_cad - total),
            "stop_price": stop_price, "max_shares": max_shares,
        }
    else:
        pos = s.get(Position, req.position_id) if req.position_id is not None else None
        if pos is not None and (pos.account_id != account_id or pos.status != "OPEN"
                                or pos.direction != DIRECTION_OF[req.side]):
            pos = None
        if pos is not None:
            suggested = max_shares = pos.shares
        if req.side == "SELL":
            # A sell brings cash in: total_cad is the negative of the net proceeds.
            total = -cash((est - commission) * to_cad)
            if req.order_type == "LIMIT" and last is not None and basis < last:
                warnings.append("limit is below the last close")
        else:  # COVER: the buy-back leaves cash
            total = cash((est + commission) * to_cad)
            if req.order_type == "LIMIT" and last is not None and basis > last:
                warnings.append("limit is above the last close")
            extra["cover"] = None
            if pos is not None:
                n = min(req.shares, pos.shares)
                released = cash(released_collateral(pos, n) * to_cad)
                # A partial cover's profit still subtracts all the borrow fees paid so far.
                fees = borrow_fees_paid(s, pos)
                extra["cover"] = {
                    "cost": cash(basis * n), "borrow_fees_paid": fees, "commission": commission,
                    "profit": realized_if_closed(s, pos, n, basis, commission) - fees,
                }

    return jsonable({
        "price_basis": basis, "price_source": source, "suggested_shares": suggested, "max_shares": max_shares,
        "stop_price": stop_price, "default_stop_pct": default_stop, "est_cost": est, "commission": commission, "currency": sym.currency,
        "convert_cad": convert_cad, "fx_fee_cad": fee_charge, "total_cad": total,
        "buying_power_after_cad": cash(power_cad - total + released), "warnings": warnings,
        "holdings": _holdings(s, account_id, sym.id), **extra,
    })
