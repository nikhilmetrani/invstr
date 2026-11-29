"""Day-account limits (spec 3.5): the checks a buy must pass, and the daily loss.

A limit that counts per day counts an order on its fill_after session date (Toronto). Reasons
are plain words, shown in the log and returned to the owner.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr import direction
from invstr.accounts import DaySettings
from invstr.data.store import last_close_on_or_before
from invstr.day.data import TORONTO, UTC, local_date
from invstr.fees import fx_fee_of
from invstr.models import AccountSnapshot, CashEntry, DayOrder, IntradayBar, Position, Symbol, Trade
from invstr.money import D, cash, px, whole
from invstr.paper.cash import net_deposits_cad, spendable
from invstr.paper.valuation import account_value, fx_on_or_before

NO_RATE = "no USD/CAD rate yet"


class LossUnknown(ValueError):
    """The daily loss can't be computed: the account holds USD and no rate is stored (for the
    day, or for a USD deposit the % base needs)."""

    def __init__(self):
        super().__init__(NO_RATE)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Naive-UTC start and end of a Toronto calendar day."""
    def utc(d: date) -> datetime:
        return datetime.combine(d, time(0), TORONTO).astimezone(UTC).replace(tzinfo=None)
    return utc(day), utc(day + timedelta(days=1))


def latest_price(s: Session, symbol_id: int, at: datetime) -> Decimal | None:
    """The latest stored intraday close at or before `at`, else the latest daily close on or
    before that day."""
    close = s.scalar(select(IntradayBar.close).where(
        IntradayBar.symbol_id == symbol_id, IntradayBar.ts <= at)
        .order_by(IntradayBar.ts.desc()).limit(1))
    if close is None:
        bar = last_close_on_or_before(s, symbol_id, local_date(at))
        close = None if bar is None else bar.close
    return None if close is None else px(D(str(close)))


@dataclass(frozen=True)
class DailyLoss:
    pnl_cad: Decimal  # realized today + open P&L; negative is a loss
    limit_cad: Decimal

    @property
    def reached(self) -> bool:
        return self.pnl_cad <= -self.limit_cad

    def text(self) -> str:
        return f"daily loss limit reached ({_cad(-self.pnl_cad)} of {_cad(self.limit_cad)})"


def _buy_rate(s: Session, position_id: int) -> Decimal:
    return s.scalar(select(Trade.fx_rate).where(Trade.position_id == position_id,
                                                Trade.side.in_(direction.OPENING_SIDES)).limit(1))


def daily_loss(s: Session, account_id: int, *, day: date, at: datetime,
               settings: DaySettings) -> DailyLoss:
    """Realized P&L of the account's sells on `day` plus the open P&L of its OPEN positions at
    the latest price by `at`, in CAD; against the limit (a CAD amount, or a % of the previous
    session's snapshot total, or of the net deposits before the first snapshot). Raises
    LossUnknown when a needed USD/CAD rate is missing."""
    fx = fx_on_or_before(s, day)
    if fx is None and holds_usd(s, account_id):
        raise LossUnknown
    pnl = Decimal(0)
    for realized, rate in s.execute(
            select(Trade.realized_pnl, Trade.fx_rate)
            .join(Position, Position.id == Trade.position_id)
            .where(Position.account_id == account_id,
                   Trade.side.in_(direction.CLOSING_SIDES), Trade.fill_date == day)):
        pnl += (realized or 0) * rate
    for pos, ccy in s.execute(
            select(Position, Symbol.currency).join(Symbol, Symbol.id == Position.symbol_id)
            .where(Position.account_id == account_id, Position.status == "OPEN")):
        price = latest_price(s, pos.symbol_id, at) or pos.avg_cost
        rate = Decimal(1) if ccy == "CAD" else (fx.rate if fx else _buy_rate(s, pos.id))
        pnl += direction.gain(pos.direction, pos.shares, pos.avg_cost, price) * rate
    if settings.max_daily_loss_kind == "CAD":
        limit = settings.max_daily_loss_value
    else:
        base = s.scalar(select(AccountSnapshot.total_cad).where(
            AccountSnapshot.account_id == account_id, AccountSnapshot.date < day)
            .order_by(AccountSnapshot.date.desc()).limit(1))
        if base is None:
            try:
                base = net_deposits_cad(s, day, account_id=account_id)
            except RuntimeError as e:  # a USD deposit dated before any stored rate
                raise LossUnknown from e
        limit = base * settings.max_daily_loss_value / 100
    return DailyLoss(cash(pnl), cash(limit))


def _whole(x: Decimal, rounding=None) -> str:
    x = x.quantize(Decimal(1), rounding=rounding) if rounding else x.quantize(Decimal(1))
    return f"{x:,.0f}"


def _cad(x: Decimal, rounding=None) -> str:
    return f"C${_whole(x, rounding)}"


def _pct(x: Decimal) -> str:
    return format(x.normalize(), "f")


def buys_on(s: Session, account_id: int, day: date) -> int:
    """FILLED and PENDING buys and shorts whose fill_after falls on `day`."""
    start, end = day_bounds(day)
    return s.scalar(select(func.count()).select_from(DayOrder).where(
        DayOrder.account_id == account_id, DayOrder.side.in_(direction.OPENING_SIDES),
        DayOrder.status.in_(("FILLED", "PENDING")),
        DayOrder.fill_after >= start, DayOrder.fill_after < end))


def open_count(s: Session, account_id: int) -> int:
    """OPEN positions plus PENDING buys and shorts."""
    positions = s.scalar(select(func.count()).select_from(Position).where(
        Position.account_id == account_id, Position.status == "OPEN"))
    pending = s.scalar(select(func.count()).select_from(DayOrder).where(
        DayOrder.account_id == account_id, DayOrder.side.in_(direction.OPENING_SIDES),
        DayOrder.status == "PENDING"))
    return positions + pending


def holds_usd(s: Session, account_id: int) -> bool:
    if s.scalar(select(CashEntry.id).where(CashEntry.account_id == account_id,
                                           CashEntry.currency == "USD").limit(1)):
        return True
    return s.scalar(select(Position.id).join(Symbol, Symbol.id == Position.symbol_id).where(
        Position.account_id == account_id, Position.status == "OPEN",
        Symbol.currency == "USD").limit(1)) is not None


def _cash_short(s: Session, account_id: int, sym: Symbol, day: date, est_cost_cad: Decimal,
                rate: Decimal) -> str | None:
    bal = spendable(s, day, account_id=account_id)
    if sym.currency == "CAD":
        need, have = est_cost_cad, bal["CAD"]
    else:
        need = est_cost_cad / rate
        fee = fx_fee_of(s, account_id)
        cad = max(bal["CAD"], Decimal(0))
        if fee.kind == "FIXED":
            convertible = max(cad - fee.value, Decimal(0)) / rate
        else:
            convertible = cad / (rate * (1 + fee.value / 100))
        have = bal["USD"] + convertible
    if need <= have:
        return None
    sign = "C$" if sym.currency == "CAD" else "US$"
    return (f"not enough cash (need {sign}{_whole(need, ROUND_CEILING)}, "
            f"have {sign}{_whole(have, ROUND_FLOOR)})")


def check_limits(s: Session, account_id: int, *, at: datetime, day: date, sym: Symbol,
                 est_cost_cad: Decimal, settings: DaySettings,
                 cash_need_cad: Decimal | None = None) -> str | None:
    """The first limit a buy or short of `sym` placed at `at`, counting toward session `day`,
    would break, or None. `est_cost_cad` (with slippage and commission) is the position's size;
    the cash check uses `cash_need_cad` when given (a short's margin), else the same."""
    if local_date(at) == day:
        hh, mm = map(int, settings.no_buys_after.split(":"))
        if at.replace(tzinfo=UTC).astimezone(TORONTO).time() > time(hh, mm):
            return f"no new buys after {settings.no_buys_after}"
    fx = fx_on_or_before(s, day)
    if fx is None and sym.currency == "USD":
        return NO_RATE
    try:
        loss = daily_loss(s, account_id, day=day, at=at, settings=settings)
    except LossUnknown as e:
        return str(e)
    if loss.reached:
        return loss.text()
    if buys_on(s, account_id, day) >= settings.max_trades_per_day:
        return f"max {settings.max_trades_per_day} trades a day reached"
    if open_count(s, account_id) >= settings.max_open_positions:
        return f"{settings.max_open_positions} open would be exceeded"
    total = account_value(s, day, fx, account_id=account_id).total_cad
    cap = settings.max_position_pct
    if total > 0 and est_cost_cad > total * cap / 100:
        pct = est_cost_cad / total * 100
        shown = f"{pct:.0f}" if pct.quantize(Decimal(1)) != cap else f"{pct:.1f}"
        return f"position would be {shown}% of the account (max {_pct(cap)}%)"
    rate = Decimal(1) if sym.currency == "CAD" else fx.rate
    need = est_cost_cad if cash_need_cad is None else cash_need_cad
    return _cash_short(s, account_id, sym, day, need, rate)


def est_cost_cad(price: Decimal, shares: Decimal, *, rate: Decimal, slippage_pct: Decimal,
                 commission: Decimal) -> Decimal:
    """A buy's cost in CAD: price plus slippage, times shares, plus commission, at `rate`."""
    return cash((price * (1 + slippage_pct / 100) * shares + commission) * rate)


def max_size_shares(price: Decimal, *, total_cad: Decimal, max_pct: Decimal, rate: Decimal,
                    slippage_pct: Decimal, commission: Decimal) -> Decimal:
    """Most whole shares (rounded down) whose estimated cost fits the max size per position."""
    room = (total_cad * max_pct / 100 - Decimal("0.01")) / rate - commission  # a cent spare
    unit = price * (1 + slippage_pct / 100)
    if room <= 0 or unit <= 0:
        return Decimal(0)
    return whole(room / unit)
