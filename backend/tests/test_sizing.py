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
    # cap 10000 / (50 x 1.40) = 142.857142..., rounded down to 4 places
    assert r.shares == D("142.8571") and r.by_cap == D("142.8571")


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
