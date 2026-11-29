"""Pure performance metrics over trades and value series (no account knowledge)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from invstr.direction import CLOSING_SIDES, closing_pct
from invstr.models import Trade
from invstr.money import cash

TWO = Decimal("0.01")


@dataclass
class TradeStats:
    closed: int
    win_rate: Decimal | None
    avg_gain_pct: Decimal | None
    avg_loss_pct: Decimal | None
    realized_cad: Decimal


def pct(x: Decimal) -> Decimal:
    return x.quantize(TWO)


def _mean(xs: list[Decimal]) -> Decimal | None:
    return (sum(xs, Decimal(0)) / len(xs)).quantize(TWO) if xs else None


def trade_stats(trades: list[Trade]) -> TradeStats:
    """Stats over closing trades (SELL and COVER). Win = realized_pnl > 0; % = pnl /
    (avg_cost x shares) for both directions."""
    closing = [t for t in trades if t.side in CLOSING_SIDES and t.realized_pnl is not None]
    wins = sum(1 for t in closing if t.realized_pnl > 0)
    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for t in closing:
        pct = closing_pct(t)
        if pct is None:
            continue
        if t.realized_pnl > 0:
            gains.append(pct)
        elif t.realized_pnl < 0:
            losses.append(pct)
    return TradeStats(
        closed=len(closing),
        win_rate=(Decimal(wins) * 100 / len(closing)).quantize(TWO) if closing else None,
        avg_gain_pct=_mean(gains),
        avg_loss_pct=_mean(losses),
        realized_cad=cash(sum((t.realized_pnl * t.fx_rate for t in closing), Decimal(0))),
    )


def cumulative_returns(points: list[tuple[date, Decimal, Decimal]]) -> list[tuple[date, Decimal]]:
    """(date, total_cad, net_deposits_cad) -> (date, cumulative chained return in %).

    Same link as valuation._chain: (V_t - F_t) / V_{t-1}, F_t the change in net deposits;
    a link after a non-positive value is skipped. 0 at the first point."""
    out: list[tuple[date, Decimal]] = []
    growth = Decimal(1)
    for i, (d, total, net) in enumerate(points):
        if i:
            _, prev_total, prev_net = points[i - 1]
            if prev_total > 0:
                growth *= (total - (net - prev_net)) / prev_total
        out.append((d, (growth - 1) * 100))
    return out


def max_drawdown(series: list[tuple[date, Decimal]]) -> Decimal:
    """Largest peak-to-trough fall of (1 + r) in %, as a number <= 0; 0 for an empty series."""
    peak = None
    worst = Decimal(0)
    for _, r in series:
        v = 1 + r / 100
        if peak is None or v > peak:
            peak = v
        if peak > 0:
            worst = min(worst, (v / peak - 1) * 100)
    return worst.quantize(TWO)
