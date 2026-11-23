import copy

import pytest
from pydantic import ValidationError

from invstr.strategy.rules import SEED_RSI_DEF, StrategyDef


def _ind(name, params):
    return {"kind": "indicator", "indicator": name, "params": params}


def _cond(left):
    return {"left": left, "op": "below", "right": {"kind": "number", "value": 30}}


def _def(**kw):
    d = copy.deepcopy(SEED_RSI_DEF)
    d.update(kw)
    return d


def test_seed_validates():
    StrategyDef.model_validate(SEED_RSI_DEF)


def test_rsi_requires_period():
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(buy_all=[_cond(_ind("rsi", {}))]))


@pytest.mark.parametrize("p", [1, 201])
def test_period_out_of_range(p):
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(buy_all=[_cond(_ind("rsi", {"period": p}))]))


@pytest.mark.parametrize("p", [2, 200])
def test_period_bounds_ok(p):
    StrategyDef.model_validate(_def(buy_all=[_cond(_ind("rsi", {"period": p}))]))


def test_close_rejects_params():
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(buy_all=[_cond(_ind("close", {"period": 5}))]))


def test_condition_count_limits():
    c = _cond(_ind("close", {}))
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(buy_all=[c] * 6))
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(buy_all=[]))


@pytest.mark.parametrize("v", [0, 100])
def test_stop_pct_bounds(v):
    with pytest.raises(ValidationError):
        StrategyDef.model_validate(_def(stop_pct=v))


def test_stop_pct_ok():
    StrategyDef.model_validate(_def(stop_pct=0.5))
