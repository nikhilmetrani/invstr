"""Returns by currency side: each side's value, gain and % in its own currency."""

import copy
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.models import (
    AccountSnapshot,
    Bar,
    CashEntry,
    DayDailyBar,
    DayReplay,
    FxRate,
    Position,
    Trade,
)
from invstr.paper.replay import STOCK_IDS, store_buy_and_hold
from invstr.replays.sides import side_lines
from tests.api.test_api import db, make_client
from tests.api.test_day_api import MON_10
from tests.paper.helpers import symbol
from tests.replays.test_common import invest_strategy, queued

D0, D1, D2, D3 = date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3), date(2026, 6, 4)


def replay(s, kind="INVESTING", status="DONE") -> DayReplay:
    rep = queued(s, invest_strategy(s), kind=kind)
    rep.start, rep.end, rep.status = D1, D3, status
    rep.definition = {**copy.deepcopy(rep.definition or {}), STOCK_IDS: []}
    s.flush()
    return rep


def entry(s, rep, day, ccy, amount, kind):
    s.add(CashEntry(account_id=rep.account_id, date=day, currency=ccy, amount=Decimal(amount),
                    kind=kind))
    s.flush()


def bought(s, rep, sym, n, price, day):
    pos = Position(account_id=rep.account_id, symbol_id=sym.id, shares=Decimal(n),
                   avg_cost=Decimal(price), opened_on=day)
    s.add(pos)
    s.flush()
    s.add(Trade(position_id=pos.id, side="BUY", shares=Decimal(n), price=Decimal(price),
                currency=sym.currency, fill_date=day, reason="SIGNAL"))
    entry(s, rep, day, sym.currency, -Decimal(n) * Decimal(price), "BUY")


def close(s, sym, day, c, table=Bar):
    if table is Bar:
        s.add(Bar(symbol_id=sym.id, date=day, open=c, high=c, low=c, close=c, adj_close=c,
                  volume=1, source="t"))
    else:
        s.add(DayDailyBar(symbol_id=sym.id, date=day, open=c, close=c, volume=1, source="t"))
    s.flush()


def snaps(s, rep, totals, net="1000", rate="1.40"):
    for day, total in totals:
        s.add(AccountSnapshot(account_id=rep.account_id, date=day, total_cad=Decimal(total),
                              net_deposits_cad=Decimal(net), usd_cad=Decimal(rate)))
    s.flush()


def test_cad_only_side(s):
    rep = replay(s)
    sym = symbol(s, "AAA")
    entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
    bought(s, rep, sym, 10, "50", D1)
    close(s, sym, D1, 50)
    close(s, sym, D2, 60)
    snaps(s, rep, [(D0, "1000"), (D1, "1000"), (D2, "1100")])
    sides = side_lines(s, rep)
    cad, usd = sides["CAD"], sides["USD"]
    assert (cad["used"], cad["currency"], cad["start_value"], cad["end_value"], cad["flows"],
            cad["gain"], cad["pct"]) == (True, "CAD", "1000.00", "1100.00", "0.00", "100.00",
                                         "10.00")
    assert [p["value"] for p in cad["series"]] == ["1000.00", "1000.00", "1100.00"]
    assert [p["pct"] for p in cad["series"]] == ["0.00", "0.00", "10.00"]
    assert (usd["used"], usd["pct"], usd["gain"]) == (False, None, "0.00")


def test_usd_side_in_usd(s):
    rep = replay(s)
    sym = symbol(s, "UUU", "USD")
    entry(s, rep, D0, "USD", "1000", "DEPOSIT")
    bought(s, rep, sym, 4, "100", D1)
    close(s, sym, D1, 100)
    close(s, sym, D2, 125)  # carried forward to D3
    snaps(s, rep, [(D0, "1400"), (D1, "1400"), (D2, "1540"), (D3, "1540")])
    usd = side_lines(s, rep)["USD"]
    assert (usd["used"], usd["start_value"], usd["end_value"], usd["gain"], usd["pct"]) == (
        True, "1000.00", "1100.00", "100.00", "10.00")
    assert side_lines(s, rep)["CAD"]["used"] is False


def test_conversion_is_a_flow_not_a_gain(s):
    rep = replay(s)
    cad_sym, usd_sym = symbol(s, "AAA"), symbol(s, "UUU", "USD")
    entry(s, rep, D0, "CAD", "2000", "DEPOSIT")
    bought(s, rep, cad_sym, 10, "50", D1)
    close(s, cad_sym, D1, 50)
    close(s, cad_sym, D3, 55)
    entry(s, rep, D2, "CAD", "-700", "FX_CONVERT")  # flat 1.40
    entry(s, rep, D2, "USD", "500", "FX_CONVERT")
    bought(s, rep, usd_sym, 5, "100", D2)
    close(s, usd_sym, D2, 100)
    close(s, usd_sym, D3, 110)
    # CAD side 2000, 2000, 1300, 1350; USD side 0, 0, 500, 550 (x 1.40)
    snaps(s, rep, [(D0, "2000"), (D1, "2000"), (D2, "2000"), (D3, "2120")], net="2000")
    sides = side_lines(s, rep)
    cad, usd = sides["CAD"], sides["USD"]
    assert (cad["flows"], cad["gain"], cad["pct"]) == ("-700.00", "50.00", "2.50")
    assert (usd["start_value"], usd["flows"], usd["gain"], usd["pct"]) == (
        "0.00", "500.00", "50.00", "10.00")
    assert [p["pct"] for p in usd["series"]] == [None, None, "0.00", "10.00"]
    # gross money moved after the first day (the D0 deposit is in the start value)
    assert (cad["moved_in"], cad["moved_out"]) == ("0.00", "700.00")
    assert (usd["moved_in"], usd["moved_out"]) == ("500.00", "0.00")
    combined = Decimal(2120) - Decimal(2000)  # total change minus deposits (none)
    assert Decimal(cad["gain"]) + Decimal(usd["gain"]) * Decimal("1.40") == combined


def test_fx_fee_is_a_cad_cost(s):
    rep = replay(s)
    entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
    entry(s, rep, D1, "CAD", "-3", "FX_CHARGE")
    snaps(s, rep, [(D0, "1000"), (D1, "997")])
    cad = side_lines(s, rep)["CAD"]
    assert (cad["flows"], cad["gain"], cad["pct"]) == ("0.00", "-3.00", "-0.30")


def test_day_replay_sides_use_day_daily_bars(s):
    rep = replay(s, kind="DAY")
    sym = symbol(s, "AAA")
    entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
    bought(s, rep, sym, 10, "50", D1)
    close(s, sym, D1, 50, DayDailyBar)
    close(s, sym, D2, 70, DayDailyBar)
    close(s, sym, D2, 999)  # an investing bar: not used for day replays
    snaps(s, rep, [(D0, "1000"), (D1, "1000"), (D2, "1200")])
    sides = side_lines(s, rep)
    assert sides["CAD"]["gain"] == "200.00"
    assert sides["CAD"]["buy_and_hold"] is None and sides["USD"]["buy_and_hold"] is None


def test_buy_and_hold_by_side(s):
    rep = replay(s)
    rep.cash_cad, rep.cash_usd = Decimal(1000), Decimal(0)
    cad_sym, usd_sym = symbol(s, "AAA"), symbol(s, "UUU", "USD")
    rep.definition = {**rep.definition, STOCK_IDS: [cad_sym.id, usd_sym.id]}
    s.add(FxRate(date=D1, usd_cad=Decimal("1.25"), source="t"))
    for sym, c1, c2 in ((cad_sym, 50, 55), (usd_sym, 100, 90)):
        close(s, sym, D1, c1)
        close(s, sym, D2, c2)
    entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
    snaps(s, rep, [(D0, "1000"), (D1, "1000"), (D2, "1000")])
    sides = side_lines(s, rep)
    cad_bh, usd_bh = sides["CAD"]["buy_and_hold"], sides["USD"]["buy_and_hold"]
    # 500 CAD each: 10 AAA (C$500 -> 550); 4 UUU (US$400 -> 360)
    assert (cad_bh["gain"], cad_bh["pct"]) == ("50.00", "10.00")
    assert (usd_bh["gain"], usd_bh["pct"]) == ("-40.00", "-10.00")
    assert [p["pct"] for p in usd_bh["series"]] == ["0.00", "0.00", "-10.00"]


def test_moved_in_and_out_are_gross(s):
    rep = replay(s)
    entry(s, rep, D0, "USD", "1000", "DEPOSIT")
    entry(s, rep, D1, "USD", "300", "FX_CONVERT")
    entry(s, rep, D2, "USD", "-100", "FX_CONVERT")
    entry(s, rep, D2, "USD", "-50", "BUY")  # not a flow
    snaps(s, rep, [(D0, "1400"), (D1, "1820"), (D2, "1610")])
    usd = side_lines(s, rep)["USD"]
    assert (usd["moved_in"], usd["moved_out"], usd["flows"]) == ("300.00", "100.00", "200.00")


def test_buy_and_hold_dollars_from_the_unrounded_return(s):
    from invstr.paper.replay import buy_and_hold
    rep = replay(s)
    rep.cash_cad, rep.cash_usd = Decimal(1000), Decimal(0)
    sym = symbol(s, "AAA")
    rep.definition = {**rep.definition, STOCK_IDS: [sym.id]}
    s.add(FxRate(date=D1, usd_cad=Decimal("1.25"), source="t"))
    close(s, sym, D1, Decimal(30))
    close(s, sym, D2, Decimal("30.01"))  # +0.0333...%
    bh = buy_and_hold(s, rep, [D1, D2], Decimal(1000))
    assert bh["return_pct"] == "0.03"
    assert (bh["gain_cad"], bh["end_value_cad"]) == ("0.33", "1000.33")  # not 0.30 from 0.03 %
    assert bh["series"][-1]["value_cad"] == "1000.33"


def test_finish_stores_sides(s):
    rep = replay(s)
    entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
    snaps(s, rep, [(D0, "1000"), (D1, "1000")])
    store_buy_and_hold(s, rep)
    assert rep.definition["replay_sides"]["CAD"]["start_value"] == "1000.00"


# --- through the API ----------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path, now=MON_10) as c:
        yield c


def test_running_replay_has_no_sides(client):
    with db(client) as s:
        rep = replay(s, status="RUNNING")
        entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
        snaps(s, rep, [(D0, "1000"), (D1, "1000")])
        s.commit()
        rid = rep.id
    assert client.get(f"/api/replays/{rid}").json()["sides"] is None
    assert all("sides" not in r for r in client.get("/api/replays").json())


def test_old_replay_computes_on_read_without_writing(client):
    with db(client) as s:
        rep = replay(s)
        entry(s, rep, D0, "CAD", "1000", "DEPOSIT")
        entry(s, rep, D1, "CAD", "10", "SELL")  # money in that isn't a flow
        snaps(s, rep, [(D0, "1000"), (D1, "1010")])
        s.commit()
        rid, before = rep.id, copy.deepcopy(rep.definition)
    body = client.get(f"/api/replays/{rid}").json()
    assert body["sides"]["CAD"]["gain"] == "10.00"
    with db(client) as s:
        assert s.scalar(select(DayReplay.definition).where(DayReplay.id == rid)) == before
