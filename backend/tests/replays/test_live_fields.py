"""The live fields of a running replay: phase, trade count, recent trades, trade marks."""

from datetime import date
from decimal import Decimal

import pytest

from invstr.day.replay import replay_result
from invstr.models import Position, Trade
from invstr.replays import common
from tests.day.test_orders import symbol
from tests.replays.test_common import START, invest_strategy, queued


def add_trade(s, rep, sym, side, day, price, avg_cost=None):
    pos = Position(account_id=rep.account_id, symbol_id=sym.id, shares=Decimal("1.5"),
                   avg_cost=Decimal(100), opened_on=day)
    s.add(pos)
    s.flush()
    s.add(Trade(position_id=pos.id, side=side, shares=Decimal("1.5"), price=Decimal(price),
                currency=sym.currency, fill_date=day, reason="SIGNAL", avg_cost=avg_cost))
    s.flush()


@pytest.fixture
def rep(s):
    r = queued(s, invest_strategy(s), kind="INVESTING")
    r.status = "RUNNING"
    s.flush()
    return r


def test_phase_follows_the_step_text(s, rep):
    rep.message = f"{common.PRICES_STEP}: daily prices (1 of 4 stocks)"
    assert replay_result(s, rep.id)["phase"] == "PRICES"
    rep.message = f"{common.REPLAYING_STEP} (1 of 4 days)"
    assert replay_result(s, rep.id)["phase"] == "REPLAYING"
    rep.message = "Starting"
    assert replay_result(s, rep.id)["phase"] is None
    rep.message, rep.status = f"{common.REPLAYING_STEP} (1 of 4 days)", "DONE"
    assert replay_result(s, rep.id)["phase"] is None


def test_recent_trades_marks_and_count(s, rep):
    sym = symbol(s, "AAA")
    days = [date(2026, 11, 18 + i) for i in range(4)]
    add_trade(s, rep, sym, "BUY", days[0], 100)
    add_trade(s, rep, sym, "BUY", days[1], 100)
    add_trade(s, rep, sym, "SELL", days[2], 110, avg_cost=Decimal(100))
    add_trade(s, rep, sym, "SELL", days[3], 90)
    rep.message = f"{common.REPLAYING_STEP} (1 of 4 days)"
    out = replay_result(s, rep.id)
    assert out["trade_count"] == 4
    assert [(t["date"], t["side"], t["result_pct"]) for t in out["recent_trades"]] == [
        (days[3].isoformat(), "SELL", None), (days[2].isoformat(), "SELL", "10.00"),
        (days[1].isoformat(), "BUY", None)]
    assert out["recent_trades"][0] == {
        "date": days[3].isoformat(), "side": "SELL", "ticker": "AAA", "shares": "1.5",
        "price": "90", "currency": "CAD", "result_pct": None}
    assert [m["side"] for m in out["trade_marks"]] == ["BUY", "BUY", "SELL", "SELL"]
    assert out["trade_marks"][0] == {
        "date": days[0].isoformat(), "side": "BUY", "ticker": "AAA", "shares": "1.5",
        "price": "100", "currency": "CAD", "result_pct": None}
    assert out["trade_marks"][2]["result_pct"] == "10.00"
    assert "series" in out


def test_list_rows_have_phase_and_count_only(s, rep):
    add_trade(s, rep, symbol(s, "AAA"), "BUY", START, 100)
    out = replay_result(s, rep.id, full=False)
    assert out["trade_count"] == 1 and "phase" in out
    assert "recent_trades" not in out and "trade_marks" not in out


def test_day_replay_has_no_trade_marks(s):
    r = queued(s, invest_strategy(s), kind="DAY")
    add_trade(s, r, symbol(s, "AAA"), "BUY", START, 100)
    out = replay_result(s, r.id)
    assert "trade_marks" not in out and len(out["recent_trades"]) == 1
