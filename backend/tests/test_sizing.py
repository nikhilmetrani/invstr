import pytest

from invstr.money import D
from invstr.sizing import SizingInput, size_position, stop_for


def _i(**kw):
    base = {
        "portfolio_value_cad": D("100000"), "risk_pct": D("1"), "concentration_pct": D("10"),
        "stop_pct": D("10"), "price": D("50"), "fx_to_cad": D("1"),
    }
    base.update(kw)
    return SizingInput(**base)


def test_stop_for():
    assert stop_for(D("50"), D("10")) == D("45.0000")


def test_owner_example_cad():
    r = size_position(_i())
    assert (r.shares, r.stop_price, r.max_loss_cad, r.cap_cad) == (
        200, D("45.0000"), D("1000"), D("10000"))


def test_usd_stock_converted():
    r = size_position(_i(fx_to_cad=D("1.40")))
    # cap 10000 / (50 x 1.40) = 142.857142..., rounded down to a whole share
    assert r.shares == 142 and r.by_cap == 142 and r.by_risk == 142


def test_price_above_the_cap_sizes_to_zero_shares():
    r = size_position(_i(price=D("20000")))
    assert r.shares == 0 and r.by_cap == 0 and r.cost_cad == 0


def test_existing_position_reduces_room():
    r = size_position(_i(existing_planned_loss_cad=D("500"), existing_exposure_cad=D("5000")))
    assert r.shares == 100


def test_over_cap_gives_zero():
    r = size_position(_i(existing_exposure_cad=D("12000")))
    assert r.shares == 0 and r.limited_by == "cap"


def test_risk_limited():
    r = size_position(_i(risk_pct=D("0.5"), concentration_pct=D("50")))
    assert r.limited_by == "risk"
    assert r.shares == 100


def test_zero_stop_rejected():
    with pytest.raises(ValueError):
        size_position(_i(stop_pct=D("0")))


def test_stop_price_overrides_stop_pct():
    r = size_position(_i(stop_price=D("48")))  # risk 2/share: 1000 / 2 = 500, cap 200
    assert r.stop_price == D("48.0000") and r.by_risk == 500 and r.shares == 200


def test_stop_price_not_below_price_rejected():
    with pytest.raises(ValueError):
        size_position(_i(stop_price=D("50")))
    with pytest.raises(ValueError):
        size_position(_i(stop_price=D("51")))


def _short(**kw):
    base = {
        "portfolio_value_cad": D("25000"), "risk_pct": D("1"), "concentration_pct": D("25"),
        "stop_pct": D("10"), "price": D("152.30"), "direction": "SHORT",
    }
    base.update(kw)
    return _i(**base)


def test_short_sizing_uses_stop_above():
    r = size_position(_short())
    assert r.stop_price == D("167.53") and r.shares == 16


def test_short_cap_limits():
    r = size_position(_short(short_room_cad=D(1000)))
    assert r.shares == 6 and r.limited_by == "short cap"


def test_short_room_none_or_nonpositive():
    assert size_position(_short()).limited_by in ("risk", "cap")
    assert size_position(_short(short_room_cad=D(-5))).shares == 0


def test_short_stop_below_price_rejected():
    with pytest.raises(ValueError, match="stop - price"):
        size_position(_short(stop_price=D("150")))
