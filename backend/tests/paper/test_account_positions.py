"""An account's positions for the Trades section (replays.common.account_positions)."""

from datetime import date
from decimal import Decimal

from invstr.models import Position, Trade
from invstr.replays.common import account_positions
from tests.paper.helpers import FRI, MON, bar, hold, load_bars, symbol

D = Decimal


def trade(s, pos, side, shares, price, on, pnl=None):
    s.add(Trade(position_id=pos.id, side=side, shares=D(shares), price=D(price), currency="CAD",
                fill_date=on, reason="SIGNAL" if side == "SELL" else "MANUAL", realized_pnl=pnl))
    s.flush()


def test_sold_held_and_imported_positions(s):
    aaa, bbb, ccc = symbol(s, "AAA"), symbol(s, "BBB"), symbol(s, "CCC")
    load_bars(s, aaa, [bar(MON, 10.0)])
    load_bars(s, bbb, [bar(MON, 12.0)])
    load_bars(s, ccc, [bar(MON, 30.0)])
    sold = hold(s, aaa, 10, "10", on=date(2026, 10, 1))
    trade(s, sold, "BUY", 10, "10", date(2026, 10, 1))
    trade(s, sold, "SELL", 10, "11", date(2026, 10, 20), pnl=D("10"))
    sold.status, sold.shares = "CLOSED", D(0)
    held = hold(s, bbb, 5, "10", on=FRI)
    trade(s, held, "BUY", 5, "10", FRI)
    imported = hold(s, ccc, 4, "25", on=date(2026, 9, 1))
    imported.source = "IMPORT"
    gone = hold(s, ccc, 1, "20", on=date(2026, 8, 1))  # replaced by a later import
    gone.source, gone.status = "IMPORT", "REPLACED"
    s.flush()

    rows = account_positions(s, 1, day=False, last_day=MON)
    by = {r["ticker"]: r for r in rows}
    assert [r["ticker"] for r in rows] == ["CCC", "AAA", "BBB"]  # by first buy
    assert by["AAA"]["open"] is False and by["AAA"]["result_cad"] == "10.00"
    assert by["AAA"]["sold_date"] == "2026-10-20" and by["AAA"]["exit"] == "SIGNAL"
    assert by["BBB"]["open"] is True and by["BBB"]["result_cad"] == "10.00"  # 5 x (12 - 10)
    assert by["CCC"]["imported"] is True and by["CCC"]["bought_date"] == "2026-09-01"
    assert by["CCC"]["buy_price"] == "25.0000" and by["CCC"]["result_cad"] == "20.00"
    assert not by["AAA"]["imported"]
    assert len([p for p in rows if p["position_id"] == gone.id]) == 0

    # since: positions still held on or after it (AAA was sold before)
    since = account_positions(s, 1, day=False, last_day=MON, since=date(2026, 11, 1))
    assert sorted(r["ticker"] for r in since) == ["BBB", "CCC"]
    assert s.get(Position, imported.id) is imported  # nothing was added to the session
    assert not s.new
