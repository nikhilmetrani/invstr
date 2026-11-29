"""A day strategy's rules in plain words."""

from __future__ import annotations

from invstr.day.rules import DayOperand, DayStrategyDef

LABELS = {
    "close": "Close", "open": "Open", "high": "High", "low": "Low", "volume": "Volume",
    "vwap": "VWAP", "or_high": "Opening range high", "or_low": "Opening range low",
    "rel_volume": "Relative volume", "gap_pct": "Gap %", "day_high": "Day high",
    "day_low": "Day low", "minutes_since_open": "Minutes since open", "rsi": "RSI",
    "sma": "SMA", "ema": "EMA", "avg_volume": "Avg volume", "lowest_low": "Lowest low",
    "highest_high": "Highest high",
}
UNITS = {"or_high": "min", "or_low": "min", "rel_volume": "days"}
OPS = {"above": ">", "below": "<", "crosses_above": "crosses above",
       "crosses_below": "crosses below"}
LEVELS = {"or_low": "the opening range low", "or_high": "the opening range high",
          "vwap": "VWAP", "day_low": "the day's low", "day_high": "the day's high"}


def _n(v: float) -> str:
    return str(int(v)) if float(v) == int(v) else f"{v:g}"


def _operand(o: DayOperand) -> str:
    if o.kind == "number":
        text = _n(o.value)
    else:
        text = LABELS[o.indicator]
        if o.params:
            v = next(iter(o.params.values()))
            text += f" {v}{' ' + UNITS[o.indicator] if o.indicator in UNITS else ''}"
    if o.bars_ago:
        text += f" {o.bars_ago} bars ago"
    if o.scale != 1:
        text = f"{_n(o.scale)} x {text}"
    return text


def _condition(c) -> str:
    if c.op in ("rising", "falling"):
        return f"{_operand(c.left)} {c.op} over {c.bars} bars"
    return f"{_operand(c.left)} {OPS[c.op]} {_operand(c.right)}"


def describe_day_strategy(defn: DayStrategyDef | dict) -> str:
    d = defn if isinstance(defn, DayStrategyDef) else DayStrategyDef.model_validate(defn)
    short = d.direction == "SHORT"
    enter, leave = ("Short", "Cover") if short else ("Buy", "Sell")
    stop_side, target_side = ("above", "below") if short else ("below", "above")
    parts = [f"{d.bar_minutes}-min bars, entries {d.entry_from}-{d.entry_until}",
             f"{enter} when " + " and ".join(_condition(c) for c in d.buy_all)]
    if d.sell_any:
        parts.append(f"{leave} when " + " or ".join(_condition(c) for c in d.sell_any))
    if d.stop.kind == "PCT":
        parts.append(f"Stop {_n(d.stop.pct)}% {stop_side} entry")
    elif d.stop.kind == "PRICE":
        parts.append(f"Stop at {_n(d.stop.price)}")
    else:
        buf = (f" {'plus' if short else 'minus'} {_n(d.stop.buffer_pct)}%"
               if d.stop.buffer_pct else "")
        parts.append(f"Stop at {LEVELS[d.stop.level]}{buf}")
    t = d.target
    if t.kind == "NONE":
        parts.append("No target")
    elif t.kind == "PCT":
        parts.append(f"Target {_n(t.pct)}% {target_side} entry")
    elif t.kind == "R":
        parts.append(f"Target {_n(t.r)}x the risk")
    elif t.kind == "PRICE":
        parts.append(f"Target at {_n(t.price)}")
    else:
        parts.append(f"Target {LEVELS[t.level]}")
    return " · ".join(parts)
