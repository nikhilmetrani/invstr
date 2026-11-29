"""The 1D chart: a day account's value rebuilt minute by minute (services/day_chart)."""

from datetime import UTC
from decimal import Decimal

from invstr.day.data import store_minutes
from invstr.models import CashEntry, Position, Trade
from invstr.paper.cash import balances
from invstr.services.day_chart import day_value_series
from tests.day.test_orders import MON, bought, day_account, mb, symbol, utc


def at(hhmm):
    return utc(hhmm).replace(tzinfo=UTC)


def test_value_each_minute_from_the_open_with_the_fill_as_a_mark(s):
    acc = day_account(s)  # C$25,000
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym, shares="10")  # filled on the 10:01 bar
    store_minutes(s, sym.id, [mb("10:01", 100.0), mb("10:30", 110.0, c=110.0)], "test")
    out = day_value_series(s, acc.id, at("11:00"), MON)
    pts = out["points"]
    assert out["day"] == MON and out["open"] == "2026-11-23T14:30:00Z" and out["close"] == "2026-11-23T21:00:00Z"
    assert len(pts) == 91 and pts[0]["t"] == "2026-11-23T14:30:00Z" and out["now"] == "2026-11-23T16:00:00Z"
    assert pts[0]["value_cad"] == Decimal("25000.00")  # nothing held before the fill
    left = balances(s, as_of=MON, account_id=acc.id)["CAD"]
    by_t = {p["t"]: p["value_cad"] for p in pts}
    assert by_t["2026-11-23T15:01:00Z"] == left + 10 * Decimal(100)
    assert by_t["2026-11-23T15:30:00Z"] == left + 10 * Decimal(110)
    assert pts[-1]["value_cad"] == left + 10 * Decimal(110)  # carried forward to now
    assert [(m["side"], m["ticker"], m["shares"], m["t"]) for m in out["marks"]] == [
        ("BUY", "SHOP", "10", "2026-11-23T15:01:00Z")]
    assert pos.shares == Decimal(10)


def test_a_past_day_runs_to_the_close_and_before_the_open_is_empty(s):
    acc = day_account(s)
    full = day_value_series(s, acc.id, at("23:00"), MON)
    assert len(full["points"]) == 390 and full["now"] == "2026-11-23T20:59:00Z"
    early = day_value_series(s, acc.id, at("09:00"), MON)
    assert early["points"] == [] and early["now"] is None


def test_day_chart_short_value(s):
    """A short counts as owed: the value rises as the price falls (built directly, since the
    day engine does not open shorts yet)."""
    acc = day_account(s)  # C$25,000
    sym = symbol(s, "SHOP")
    pos = Position(account_id=acc.id, symbol_id=sym.id, shares=Decimal(10),
                   avg_cost=Decimal(100), stop_price=None, opened_on=MON, status="OPEN",
                   direction="SHORT", collateral=Decimal("500.00"), opened_at=utc("09:31"))
    s.add(pos)
    s.flush()
    tr = Trade(position_id=pos.id, side="SHORT", shares=Decimal(10), price=Decimal(100),
               currency="CAD", fill_date=MON, filled_at=utc("09:31"), reason="MANUAL",
               commission=Decimal(0), realized_pnl=Decimal(0), fx_rate=Decimal(1))
    s.add(tr)
    s.flush()
    s.add(CashEntry(account_id=acc.id, date=MON, currency="CAD", amount=Decimal("1000.00"),
                    kind="SHORT", trade_id=tr.id, position_id=pos.id))
    s.flush()
    cover = Trade(position_id=pos.id, side="COVER", shares=Decimal(10), price=Decimal(98),
                  currency="CAD", fill_date=MON, filled_at=utc("09:45"), reason="MANUAL",
                  commission=Decimal(0), realized_pnl=Decimal(20), fx_rate=Decimal(1),
                  avg_cost=Decimal(100))
    s.add(cover)
    s.flush()
    s.add(CashEntry(account_id=acc.id, date=MON, currency="CAD", amount=Decimal("-980.00"),
                    kind="COVER", trade_id=cover.id, position_id=pos.id))
    s.flush()
    store_minutes(s, sym.id, [mb("09:31", 100.0), mb("09:40", 100.0, c=98.0),
                              mb("09:50", 90.0)], "test")
    out = day_value_series(s, acc.id, at("10:00"), MON)
    by_t = {p["t"]: p["value_cad"] for p in out["points"]}
    assert by_t["2026-11-23T14:31:00Z"] == Decimal("25000.00")
    assert by_t["2026-11-23T14:40:00Z"] == by_t["2026-11-23T14:31:00Z"] + Decimal("20.00")
    assert by_t["2026-11-23T14:50:00Z"] == Decimal("25020.00")  # covered at 09:45: flat
    assert [(m["side"], m["result_pct"]) for m in out["marks"]] == [
        ("SHORT", None), ("COVER", Decimal("2.00"))]
