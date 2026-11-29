"""Well-known strategies added once to every install (see seed.add_strategy_library).

Each is an ordinary, editable strategy; deleting one doesn't bring it back. The first buy rule
also ranks signals, so it is the one that says how strong a signal is.
"""

from __future__ import annotations


def _ind(name: str, period: int | None = None) -> dict:
    return {"kind": "indicator", "indicator": name,
            "params": {} if period is None else {"period": period}}


def _num(value: float) -> dict:
    return {"kind": "number", "value": value}


def _rule(left: dict, op: str, right: dict) -> dict:
    return {"left": left, "op": op, "right": right}


LIBRARY: list[tuple[str, dict]] = [
    # Long-term trend change: the 50-day average crossing the 200-day average.
    ("Golden cross 50/200", {
        "buy_all": [_rule(_ind("sma", 50), "crosses_above", _ind("sma", 200))],
        "sell_any": [_rule(_ind("sma", 50), "crosses_below", _ind("sma", 200))],
        "stop_pct": 15,
    }),
    # Faster trend following (the MACD idea), only while above the 200-day average.
    ("EMA crossover 12/26", {
        "buy_all": [_rule(_ind("ema", 12), "crosses_above", _ind("ema", 26)),
                    _rule(_ind("close"), "above", _ind("sma", 200))],
        "sell_any": [_rule(_ind("ema", 12), "crosses_below", _ind("ema", 26))],
        "stop_pct": 8,
    }),
    # Short pullbacks in an uptrend (Connors RSI 2): very oversold on a 2-day RSI, out on a
    # bounce above the 5-day average.
    ("RSI 2 pullback", {
        "buy_all": [_rule(_ind("rsi", 2), "below", _num(10)),
                    _rule(_ind("close"), "above", _ind("sma", 200))],
        "sell_any": [_rule(_ind("close"), "above", _ind("sma", 5))],
        "stop_pct": 10,
    }),
    # Donchian / Turtle-style breakout: a new 20-day high on above-average volume, out on a
    # new 10-day low.
    ("20-day breakout", {
        "buy_all": [_rule(_ind("close"), "above", _ind("highest_high", 20)),
                    _rule(_ind("volume"), "above", _ind("avg_volume", 20))],
        "sell_any": [_rule(_ind("close"), "below", _ind("lowest_low", 10))],
        "stop_pct": 10,
    }),
    # After a fall: no new low for a month, calmer than the last three months, back above the
    # 50-day average. Out on a new 20-day low.
    ("Stabilized after a fall", {
        "buy_all": [_rule(_ind("days_since_low", 120), "above", _num(20)),
                    _rule(_ind("volatility", 20), "below", _ind("volatility", 60)),
                    _rule(_ind("close"), "above", _ind("sma", 50))],
        "sell_any": [_rule(_ind("close"), "below", _ind("lowest_low", 20))],
        "stop_pct": 12,
    }),
]


# Bearish mirrors of the above, added once per install (seed.add_short_strategy_library).
SHORT_LIBRARY: list[tuple[str, dict]] = [
    ("Death cross 50/200", {
        "direction": "SHORT",
        "buy_all": [_rule(_ind("sma", 50), "crosses_below", _ind("sma", 200))],
        "sell_any": [_rule(_ind("sma", 50), "crosses_above", _ind("sma", 200))],
        "stop_pct": 8,
    }),
    ("Breakdown below 20-day low", {
        "direction": "SHORT",
        "buy_all": [_rule(_ind("close"), "below", _ind("lowest_low", 20)),
                    _rule(_ind("sma", 50), "below", _ind("sma", 200))],
        "sell_any": [_rule(_ind("close"), "above", _ind("sma", 20))],
        "stop_pct": 8,
    }),
    ("RSI 2 overbought fade", {
        "direction": "SHORT",
        "buy_all": [_rule(_ind("rsi", 2), "above", _num(95)),
                    _rule(_ind("close"), "below", _ind("sma", 200))],
        "sell_any": [_rule(_ind("rsi", 2), "below", _num(30))],
        "stop_pct": 8,
    }),
]
