from invstr.fees import FxFee, cad_needed_for_usd, fee_cad
from invstr.money import D


def test_pct_fee():
    assert fee_cad(FxFee("PCT", D("1.5")), D("1000.00")) == D("15.00")


def test_fixed_fee_once_per_conversion():
    assert fee_cad(FxFee("FIXED", D("2.00")), D("1000.00")) == D("2.00")
    assert fee_cad(FxFee("FIXED", D("2.00")), D("0")) == D("0.00")


def test_cad_needed_for_usd_fixed():
    assert cad_needed_for_usd(D("100.00"), D("1.40"), FxFee("FIXED", D("2.00"))) == D("142.00")


def test_cad_needed_for_usd_pct():
    assert cad_needed_for_usd(D("100"), D("1.40"), FxFee("PCT", D("1.5"))) == D("142.10")
