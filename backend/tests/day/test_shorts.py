"""Day short brackets: specs, stop and target maths, and placing a short."""

from decimal import Decimal as D

import pandas as pd
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from invstr.accounts import update_account
from invstr.day.library import DAY_LIBRARY, DAY_SHORT_LIBRARY
from invstr.day.orders import (
    EXIT_REASONS,
    place_bracket,
    sell_now,
    short_fill_price,
    stop_from_spec,
    target_from_spec,
)
from invstr.day.rules import DayStrategyDef, StopSpec
from invstr.models import DayOrder, Position
from invstr.money import px
from tests.day.test_orders import bought, bracket, day_account, symbol, utc


def test_short_target_by_r():
    assert target_from_spec({"kind": "R", "r": 2}, D("142.18"), D("143.60"), "SHORT") == D("139.34")


def test_short_target_pct_and_price():
    assert target_from_spec({"kind": "PCT", "pct": 2}, D(100), D(101), "SHORT") == px("98")
    assert target_from_spec({"kind": "PRICE", "price": 99}, D(100), D(101), "SHORT") == px("99")
    assert target_from_spec({"kind": "PRICE", "price": 101}, D(100), D(102), "SHORT") is None


def _levels(or_high: float, or_low: float) -> pd.DataFrame:
    """Six 1-minute bars from the open whose first five set the opening range."""
    idx = pd.date_range("2026-11-23 14:30", periods=6, freq="1min")
    return pd.DataFrame({"open": [142.0] * 6, "high": [or_high] + [142.5] * 5,
                         "low": [or_low] + [141.5] * 5, "close": [142.0] * 6,
                         "volume": [1000] * 6}, index=idx)


def test_short_stop_level_must_be_above():
    df = _levels(143.60, 141.0)
    spec = {"kind": "LEVEL", "level": "or_high", "or_minutes": 5}
    assert stop_from_spec(spec, D("142.18"), df, "SHORT") == px("143.60")
    buffered = {**spec, "buffer_pct": 0.5}
    assert stop_from_spec(buffered, D("142.18"), df, "SHORT") == px(D("143.60") * D("1.005"))
    low = {"kind": "LEVEL", "level": "or_low", "or_minutes": 5}
    assert stop_from_spec(low, D("142.18"), df, "SHORT") is None


def test_short_stop_pct_and_price():
    assert stop_from_spec({"kind": "PCT", "pct": 1}, D(100), None, "SHORT") == px("101")
    assert stop_from_spec({"kind": "PRICE", "price": 101}, D(100), None, "SHORT") == px("101")
    assert stop_from_spec({"kind": "PRICE", "price": 99}, D(100), None, "SHORT") is None


def test_short_fill_price_takes_off_slippage():
    assert short_fill_price(D(100), D("0.05")) == px("99.95")


def _def(direction, stop, target):
    return {"markets": ["US"], "buy_all": [{"left": {"kind": "indicator", "indicator": "close"},
                                           "op": "below",
                                           "right": {"kind": "indicator", "indicator": "vwap"}}],
            "stop": stop, "target": target, "direction": direction}


def test_day_short_def_rejects_long_levels():
    with pytest.raises(ValidationError, match="a short's stop must be above the entry"):
        DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "or_low"},
                                           {"kind": "R", "r": 2}))
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "or_high"},
                                           {"kind": "LEVEL", "level": "day_high"}))
    with pytest.raises(ValidationError):  # a long keeps its sets
        DayStrategyDef.model_validate(_def("LONG", {"kind": "LEVEL", "level": "day_high"},
                                           {"kind": "R", "r": 2}))
    with pytest.raises(ValidationError):
        DayStrategyDef.model_validate(_def("LONG", {"kind": "PCT", "pct": 1},
                                           {"kind": "LEVEL", "level": "day_low"}))
    ok = DayStrategyDef.model_validate(_def("SHORT", {"kind": "LEVEL", "level": "day_high"},
                                            {"kind": "LEVEL", "level": "or_low"}))
    assert ok.direction == "SHORT"


def test_short_library_validates():
    names = [n for n, _ in DAY_SHORT_LIBRARY]
    assert names == ["Opening range breakdown", "VWAP rejection"]
    for _, definition in DAY_SHORT_LIBRARY:
        assert DayStrategyDef.model_validate(definition).direction == "SHORT"
    assert not {n for n, _ in DAY_LIBRARY} & set(names)


def short_account(s, **kw):
    acc = day_account(s, **kw)
    update_account(s, acc.id, short_enabled=True)
    return acc


def short(sym, **kw):
    return bracket(sym, stop=kw.pop("stop", StopSpec(kind="PCT", pct=1)), side="SHORT", **kw)


def test_place_short_bracket_refused_when_off(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    with pytest.raises(ValueError, match="shorting is off for this account"):
        place_bracket(s, acc.id, short(sym), at=utc("10:00"))


def test_place_short_bracket_refused_with_long_held(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    bought(s, acc, sym)
    with pytest.raises(ValueError, match="Sell your shares first, then short"):
        place_bracket(s, acc.id, short(sym), at=utc("10:05"))


def test_short_refused_beside_pending_buy_and_buy_beside_pending_short(s):
    acc = short_account(s)
    sym, other = symbol(s, "SHOP"), symbol(s, "RY")
    place_bracket(s, acc.id, bracket(sym), at=utc("10:00"))
    with pytest.raises(ValueError, match="Sell your shares first, then short"):
        place_bracket(s, acc.id, short(sym), at=utc("10:00"))
    place_bracket(s, acc.id, short(other), at=utc("10:00"))
    with pytest.raises(ValueError, match="Cover first, then buy"):
        place_bracket(s, acc.id, bracket(other), at=utc("10:00"))


def test_place_short_bracket(s):
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym), at=utc("10:00"))
    assert (order.side, order.status, order.shares) == ("SHORT", "PENDING", D(10))


def test_short_counts_toward_trades_and_open_limits(s):
    acc = short_account(s, max_trades_per_day=1)
    a, b = symbol(s, "SHOP"), symbol(s, "RY")
    place_bracket(s, acc.id, short(a), at=utc("10:00"))
    with pytest.raises(ValueError, match="max 1 trades a day reached"):
        place_bracket(s, acc.id, bracket(b), at=utc("10:00"))


def test_short_blocked_after_no_buys_after(s):
    acc = short_account(s, no_buys_after="15:00")
    sym = symbol(s, "SHOP")
    with pytest.raises(ValueError, match="no new buys after 15:00"):
        place_bracket(s, acc.id, short(sym), at=utc("15:01"))


def test_short_cash_check_uses_margin(s):
    # About C$5,000 cash left after a C$20,000 buy: an 80-share short at ~100 (C$8,000) locks
    # only its 50 % margin (~C$4,000), where a buy of the same would need C$8,000.
    acc = short_account(s, max_position_pct=100)
    sym, other = symbol(s, "SHOP"), symbol(s, "RY")
    bought(s, acc, other, shares="200")
    with pytest.raises(ValueError, match="not enough cash"):
        place_bracket(s, acc.id, bracket(sym, shares="80"), at=utc("10:05"))
    order = place_bracket(s, acc.id, short(sym, shares="80"), at=utc("10:05"))
    assert order.side == "SHORT"


def test_risk_sized_short_respects_short_cap(s):
    acc = short_account(s, max_position_pct=100)
    update_account(s, acc.id, max_short_pct=D(4))  # C$1,000 of C$25,000
    sym = symbol(s, "SHOP")
    order = place_bracket(s, acc.id, short(sym, shares=None), at=utc("10:00"))
    assert order.shares == D(10)  # C$1,000 of room at 100; the risk alone would allow 250


def test_exit_reasons_and_sell_now_covers_a_short(s):
    assert EXIT_REASONS == ("MANUAL", "RULE", "LIMIT", "MARGIN_CALL")
    acc = short_account(s)
    sym = symbol(s, "SHOP")
    pos = Position(account_id=acc.id, symbol_id=sym.id, shares=D(10), avg_cost=px("100"),
                   opened_on=utc("10:00").date(), status="OPEN", source="APP", direction="SHORT",
                   collateral=D("1500.00"))
    s.add(pos)
    s.flush()
    order = sell_now(s, acc.id, pos.id, at=utc("10:10"), reason="MARGIN_CALL")
    assert (order.side, order.reason, order.shares) == ("COVER", "MARGIN_CALL", D(10))
    with pytest.raises(ValueError, match="already has a pending"):
        sell_now(s, acc.id, pos.id, at=utc("10:11"))
    assert s.scalars(select(DayOrder).where(DayOrder.position_id == pos.id)).one() is order
