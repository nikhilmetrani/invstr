from decimal import Decimal as D

from invstr import direction as dr


def test_short_value_and_pnl_flip():
    assert dr.market_value("SHORT", D(40), D("141.10")) == D("-5644.00")
    assert dr.unrealized("SHORT", D(40), D("152.30"), D("141.10")) == D("448.00")
    assert dr.unrealized("LONG", D(40), D("152.30"), D("141.10")) == D("-448.00")


def test_short_stop_hits_on_high_and_gaps_fill_at_open():
    assert dr.stop_hit("SHORT", D(150), D(168), D("167.53"))
    assert not dr.stop_hit("SHORT", D(150), D(167), D("167.53"))
    assert dr.stop_fill("SHORT", D(175), D("167.53")) == D(175)
    assert dr.stop_from_pct(D("152.30"), D(10), "SHORT") == D("167.53")


def test_long_mirrors_and_targets():
    assert dr.stop_hit("LONG", D(99), D(110), D(100))
    assert dr.stop_fill("LONG", D(90), D(100)) == D(90)
    assert dr.stop_from_pct(D(100), D(10), "LONG") == D(90)
    assert dr.target_hit("LONG", D(90), D(120), D(120))
    assert dr.target_fill("LONG", D(125), D(120)) == D(125)
    assert dr.target_hit("SHORT", D(80), D(90), D(80))
    assert dr.target_fill("SHORT", D(75), D(80)) == D(75)
    assert dr.gain("SHORT", D(2), D(10), D("9.5")) == D(1)
    assert dr.sign("SHORT") == -1 and dr.sign("LONG") == 1
