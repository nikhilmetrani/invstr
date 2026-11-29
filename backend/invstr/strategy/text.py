"""A strategy's rules in plain words (the same wording as frontend/src/strategyText.ts)."""

from __future__ import annotations

INDICATOR_LABELS = {
    "rsi": "RSI", "sma": "SMA", "ema": "EMA", "close": "Close", "open": "Open", "high": "High",
    "low": "Low", "volume": "Volume", "avg_volume": "Avg volume", "lowest_low": "Lowest low",
    "highest_high": "Highest high", "days_since_low": "Days since low",
    "volatility": "Volatility %",
}
OP_LABELS = {"above": ">", "below": "<", "crosses_above": "crosses above",
             "crosses_below": "crosses below"}
NEEDS_PERIOD = {"rsi", "sma", "ema", "avg_volume", "lowest_low", "highest_high",
                "days_since_low", "volatility"}


def _number(v: float) -> str:
    return str(int(v)) if float(v) == int(v) else str(v)


def _operand(o: dict) -> str:
    if o["kind"] == "number":
        return _number(o["value"])
    ind = o["indicator"]
    period = (o.get("params") or {}).get("period")
    if period is not None and ind in NEEDS_PERIOD:
        return f"{INDICATOR_LABELS[ind]} {period}"
    return INDICATOR_LABELS[ind]


def _condition(c: dict) -> str:
    return f"{_operand(c['left'])} {OP_LABELS[c['op']]} {_operand(c['right'])}"


def describe_strategy(definition: dict) -> str:
    """"Buy when RSI 14 < 30 · Sell when RSI 14 > 70 · Stop 10%" ("Short when … · Cover
    when …" for a short strategy)."""
    enter, leave = (("Short", "Cover") if definition.get("direction") == "SHORT"
                    else ("Buy", "Sell"))
    return " · ".join([
        f"{enter} when " + " and ".join(_condition(c) for c in definition["buy_all"]),
        f"{leave} when " + " or ".join(_condition(c) for c in definition["sell_any"]),
        f"Stop {_number(definition['stop_pct'])}%",
    ])


def describe_conditions(conditions: list[dict]) -> str:
    """"RSI 14 < 30 and Close crosses above SMA 50" """
    return " and ".join(_condition(c) for c in conditions)


IS_LABELS = {"above": "is above", "below": "is below", "crosses_above": "crosses above",
             "crosses_below": "crosses below"}


def describe_condition_is(c: dict) -> str:
    """"RSI 14 is above 70" (a condition as a clause after "Sells when")."""
    return f"{_operand(c['left'])} {IS_LABELS[c['op']]} {_operand(c['right'])}"
