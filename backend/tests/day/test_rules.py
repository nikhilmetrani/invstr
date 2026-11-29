from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from invstr.day.library import DAY_LIBRARY, DAY_SHORT_LIBRARY
from invstr.day.rules import (
    DayCondition,
    DayOperand,
    DayStrategyDef,
    buy_signal,
    condition_mask,
    level_value,
    sell_signal,
    strength,
)
from invstr.day.text import describe_day_strategy
from invstr.models import Strategy
from invstr.seed import seed
from tests.day.test_indicators import bars


def ind(name, **params):
    return {"kind": "indicator", "indicator": name, "params": params}


def cond(left, op, right=None, **kw):
    return DayCondition.model_validate({"left": left, "op": op, "right": right, **kw})


def num(v):
    return {"kind": "number", "value": v}


def base(**over):
    d = {"markets": ["US"], "buy_all": [{"left": ind("close"), "op": "above", "right": num(1)}],
         "stop": {"kind": "PCT", "pct": 1}}
    d.update(over)
    return d


def test_scale_changes_outcome():
    df = bars([(10, 10, 10, 10, 100), (10, 10, 10, 10, 100)])
    right = {**ind("close"), "scale": 0.99}
    assert condition_mask(cond(ind("close"), "above", right), df).iloc[-1]
    assert not condition_mask(cond(ind("close"), "above", ind("close")), df).iloc[-1]


def test_bars_ago_changes_outcome():
    df = bars([(5, 5, 5, 5, 1), (8, 8, 8, 8, 1), (10, 10, 10, 10, 1)])
    assert condition_mask(cond(ind("close"), "above", num(9)), df).iloc[-1]
    assert not condition_mask(cond({**ind("close"), "bars_ago": 1}, "above", num(9)), df).iloc[-1]


def test_rising_over_three_bars():
    up = bars([(1, 1, 1, c, 1) for c in (1, 2, 3, 4)])
    flat = bars([(1, 1, 1, c, 1) for c in (1, 2, 2, 4)])
    c = cond(ind("close"), "rising", bars=3)
    assert condition_mask(c, up).iloc[-1]
    assert not condition_mask(c, flat).iloc[-1]
    assert condition_mask(cond(ind("close"), "falling", bars=3), up).iloc[-1] is False or \
        not condition_mask(cond(ind("close"), "falling", bars=3), up).iloc[-1]


def test_signals_and_strength():
    df = bars([(10, 10, 10, 10, 1), (11, 11, 11, 11, 1)])
    d = DayStrategyDef.model_validate(base(
        buy_all=[{"left": ind("close"), "op": "above", "right": num(10)}],
        sell_any=[{"left": ind("close"), "op": "below", "right": num(5)}]))
    assert buy_signal(d, df, None, None)
    assert not sell_signal(d, df, None, None)
    assert strength(d, df, None, None) == pytest.approx(0.1)
    assert level_value("day_low", df) == 10


@pytest.mark.parametrize("over", [
    {"entry_from": "10:00", "entry_until": "09:45"},
    {"entry_from": "09:00"},
    {"entry_until": "16:00"},
    {"buy_all": [{"left": ind("close"), "op": "rising", "right": num(1)}]},
    {"buy_all": [{"left": ind("close"), "op": "above"}]},
    {"buy_all": [{"left": ind("close"), "op": "below"}]},
    {"stop": {"kind": "LEVEL"}},
    {"buy_all": [{"left": ind("rsi", period=1), "op": "below", "right": num(1)}]},
    {"buy_all": [{"left": ind("or_high", minutes=61), "op": "below", "right": num(1)}]},
    {"buy_all": [{"left": ind("rel_volume", days=1), "op": "below", "right": num(1)}]},
    {"buy_all": [{"left": {**ind("close"), "scale": 0}, "op": "below", "right": num(1)}]},
    {"markets": []},
])
def test_validation_errors(over):
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(base(**over))


def test_library_validates_and_describes():
    names = [n for n, _ in DAY_LIBRARY]
    assert names == ["ORB + VWAP", "VWAP pullback", "Gap and go", "VWAP reclaim",
                     "Stretched below VWAP"]
    for _, definition in DAY_LIBRARY:
        d = DayStrategyDef.model_validate(definition)
        text = describe_day_strategy(d)
        assert "Stop" in text and ("Target" in text or "No target" in text)
    orb = describe_day_strategy(DAY_LIBRARY[0][1])
    assert "opening range low" in orb and "2x the risk" in orb


def test_operand_defaults():
    assert DayOperand.model_validate(ind("close")).scale == 1.0


def test_seed_day_library_once_inactive_and_deleted_stays_deleted(s):
    seed(s, date(2026, 11, 23))
    rows = s.scalars(select(Strategy).where(Strategy.kind == "DAY")).all()
    library = [*DAY_LIBRARY, *DAY_SHORT_LIBRARY]
    assert sorted(r.name for r in rows) == sorted(n for n, _ in library)
    assert all(not r.active for r in rows)
    s.delete(rows[0])
    s.commit()
    seed(s, date(2026, 11, 24))
    assert len(s.scalars(select(Strategy).where(Strategy.kind == "DAY")).all()) == len(library) - 1


def test_day_library_skips_taken_names(s):
    s.add(Strategy(name="Gap and go", definition={"mine": True}, active=False))
    s.commit()
    seed(s, date(2026, 11, 23))
    assert s.scalars(select(Strategy).where(Strategy.name == "Gap and go")).one().definition == {"mine": True}


def test_orb_cross_fires_on_first_bar_after_range():
    rows = [(10, 10, 9, 10, 100)] * 5 + [(10, 11, 10, 11, 100)]
    df = bars(rows)
    d = DayStrategyDef.model_validate(DAY_LIBRARY[0][1])
    assert condition_mask(d.buy_all[0], df).iloc[-1]
    assert buy_signal(d, df, None, None)


def test_markets_reject_duplicates():
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(base(markets=["US", "US"]))


def test_opening_range_ignores_bars_before_open():
    from datetime import datetime
    pre = bars([(99, 99, 1, 50, 1)], start=datetime(2026, 11, 23, 14, 0))
    rest = bars([(10, 10, 9, 10, 100)] * 6)
    import pandas as pd

    from invstr.day.indicators import opening_range_low
    lo = opening_range_low(pd.concat([pre, rest]), 5)
    assert lo.iloc[-1] == 9


def test_price_stop_and_target_validate_and_read_in_words():
    import pytest
    from pydantic import ValidationError

    from invstr.day.rules import StopSpec, TargetSpec

    with pytest.raises(ValidationError):
        StopSpec(kind="PRICE")
    with pytest.raises(ValidationError):
        TargetSpec(kind="PRICE", price=0)
    d = {**DAY_LIBRARY[0][1], "stop": {"kind": "PRICE", "price": 98.5},
         "target": {"kind": "PRICE", "price": 103}}
    text = describe_day_strategy(d)
    assert "Stop at 98.5" in text and "Target at 103" in text


def test_short_day_strategy_reads_short_and_cover():
    d = {**DAY_LIBRARY[0][1], "direction": "SHORT", "stop": {"kind": "PCT", "pct": 1},
         "target": {"kind": "PCT", "pct": 2},
         "sell_any": DAY_LIBRARY[0][1]["buy_all"]}
    text = describe_day_strategy(d)
    assert "Short when " in text and "Cover when " in text and "Buy when" not in text
    assert "Stop 1% above entry" in text and "Target 2% below entry" in text
