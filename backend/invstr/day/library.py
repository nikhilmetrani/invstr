"""Day strategies added once to every install (see seed.add_day_strategy_library), inactive until
the owner assigns them. Thresholds follow spec 3.4; the numbers are the builder's."""

from __future__ import annotations


def _ind(name: str, n: int | None = None, scale: float = 1.0, bars_ago: int = 0) -> dict:
    params = {}
    if n is not None:
        params = {({"or_high": "minutes", "or_low": "minutes", "rel_volume": "days"}
                   .get(name, "period")): n}
    return {"kind": "indicator", "indicator": name, "params": params,
            "scale": scale, "bars_ago": bars_ago}


def _num(value: float) -> dict:
    return {"kind": "number", "value": value}


def _rule(left: dict, op: str, right: dict | None = None, bars: int = 3) -> dict:
    return {"left": left, "op": op, "right": right, "bars": bars}


DAY_LIBRARY: list[tuple[str, dict]] = [
    # Owner's pick. Break of the 5-minute opening range high while above VWAP; stop at the range
    # low; target 2x the risk.
    ("ORB + VWAP", {
        "markets": ["US", "CA"], "bar_minutes": 1,
        "entry_from": "09:35", "entry_until": "11:30",
        "buy_all": [_rule(_ind("close"), "crosses_above", _ind("or_high", 5)),
                    _rule(_ind("close"), "above", _ind("vwap"))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "or_low"},
        "target": {"kind": "R", "r": 2},
    }),
    # Uptrend (above VWAP, 20-bar EMA rising) dips to within 0.2% of VWAP without breaking the
    # last 10 bars' low, and closes back above on above-average volume. Stop 0.3% under VWAP.
    ("VWAP pullback", {
        "markets": ["US", "CA"], "bar_minutes": 5,
        "entry_from": "10:00", "entry_until": "15:00",
        "buy_all": [_rule(_ind("close"), "above", _ind("vwap")),
                    _rule(_ind("ema", 20), "rising", None, 3),
                    _rule(_ind("low"), "below", _ind("vwap", scale=1.002)),
                    _rule(_ind("low"), "above", _ind("lowest_low", 10)),
                    _rule(_ind("volume"), "above", _ind("avg_volume", 10))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "vwap", "buffer_pct": 0.3},
        "target": {"kind": "R", "r": 2},
    }),
    # Gap above 3% on over 2x the usual volume so far (14 days); buy the break of the first
    # 5-minute high, only 09:35-10:00 (the first 30 minutes).
    ("Gap and go", {
        "markets": ["US", "CA"], "bar_minutes": 1,
        "entry_from": "09:35", "entry_until": "10:00",
        "buy_all": [_rule(_ind("close"), "crosses_above", _ind("or_high", 5)),
                    _rule(_ind("gap_pct"), "above", _num(3)),
                    _rule(_ind("rel_volume", 14), "above", _num(2))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "or_low"},
        "target": {"kind": "R", "r": 2},
    }),
    # Below VWAP three bars ago, crosses back above on volume over 2x the 20-bar average.
    # Stop under the day's low so far (0.2% buffer).
    ("VWAP reclaim", {
        "markets": ["US", "CA"], "bar_minutes": 5,
        "entry_from": "10:00", "entry_until": "11:30",
        "buy_all": [_rule(_ind("close"), "crosses_above", _ind("vwap")),
                    _rule(_ind("close", bars_ago=3), "below", _ind("vwap", bars_ago=3)),
                    _rule(_ind("volume"), "above", _ind("avg_volume", 20, scale=2))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "day_low", "buffer_pct": 0.2},
        "target": {"kind": "R", "r": 2},
    }),
    # Mean reversion: 2% below VWAP and RSI 3 under 10. Target VWAP; tight 1.5% stop.
    ("Stretched below VWAP", {
        "markets": ["US", "CA"], "bar_minutes": 1,
        "entry_from": "10:00", "entry_until": "15:00",
        "buy_all": [_rule(_ind("close"), "below", _ind("vwap", scale=0.98)),
                    _rule(_ind("rsi", 3), "below", _num(10))],
        "sell_any": [],
        "stop": {"kind": "PCT", "pct": 1.5},
        "target": {"kind": "LEVEL", "level": "vwap"},
    }),
]


# Short mirrors of "ORB + VWAP" and "VWAP pullback", added once per install
# (seed.add_day_short_strategy_library).
DAY_SHORT_LIBRARY: list[tuple[str, dict]] = [
    # Break of the 5-minute opening range low while below VWAP; stop at the range high; target
    # 2x the risk.
    ("Opening range breakdown", {
        "direction": "SHORT",
        "markets": ["US", "CA"], "bar_minutes": 1,
        "entry_from": "09:35", "entry_until": "11:30",
        "buy_all": [_rule(_ind("close"), "crosses_below", _ind("or_low", 5)),
                    _rule(_ind("close"), "below", _ind("vwap"))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "or_high"},
        "target": {"kind": "R", "r": 2},
    }),
    # Downtrend (below VWAP, 20-bar EMA falling) bounces to within 0.2% of VWAP without breaking
    # the last 10 bars' high, and closes back below on above-average volume. Stop 0.3% over
    # VWAP; target the day's low so far.
    ("VWAP rejection", {
        "direction": "SHORT",
        "markets": ["US", "CA"], "bar_minutes": 5,
        "entry_from": "10:00", "entry_until": "15:00",
        "buy_all": [_rule(_ind("close"), "below", _ind("vwap")),
                    _rule(_ind("ema", 20), "falling", None, 3),
                    _rule(_ind("high"), "above", _ind("vwap", scale=0.998)),
                    _rule(_ind("high"), "below", _ind("highest_high", 10)),
                    _rule(_ind("volume"), "above", _ind("avg_volume", 10))],
        "sell_any": [],
        "stop": {"kind": "LEVEL", "level": "vwap", "buffer_pct": 0.3},
        "target": {"kind": "LEVEL", "level": "day_low"},
    }),
]
