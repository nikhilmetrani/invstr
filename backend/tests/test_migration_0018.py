import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade


def _signal(c, side):
    c.execute(text(
        "INSERT INTO signals (run_date, strategy_id, symbol_id, side, close, rank_score,"
        f" late, status) VALUES ('2026-11-27', 1, 1, '{side}', '10', 1, 0, 'NEW')"))


def test_0018_up_and_down(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0017")
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
            " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES"
            " (1, 'A', 'paper', '1', '10', '10', '0', 'PCT', '0')"))
        c.execute(text("INSERT INTO symbols (id, ticker, name, currency, exchange)"
                       " VALUES (1, 'AAPL', 'Apple', 'USD', 'NASDAQ')"))
        c.execute(text(
            "INSERT INTO positions (id, account_id, symbol_id, shares, avg_cost, opened_on,"
            " status, source) VALUES (1, 1, 1, '10', '100', '2026-11-01', 'OPEN', 'APP')"))
        c.execute(text("INSERT INTO strategies (id, name, definition, active)"
                       " VALUES (1, 'S', '{}', 1)"))
    upgrade_to(eng)
    with eng.begin() as c:
        pos = c.execute(text("SELECT direction, collateral FROM positions")).one()
        assert tuple(pos) == ("LONG", None)
        acc = c.execute(text("SELECT short_enabled, short_margin_pct, borrow_fee_pct,"
                             " short_stop_pct, max_short_pct FROM accounts")).one()
        assert tuple(acc) == (0, "50", "3.0", "10", "30")
    insp = inspect(eng)
    assert "position_id" in {c["name"] for c in insp.get_columns("cash_entries")}
    assert "trigger" in {c["name"] for c in insp.get_columns("orders")}
    assert "side" in {c["name"] for c in insp.get_columns("day_scans")}
    with eng.begin() as c:
        _signal(c, "SHORT")
    with pytest.raises(IntegrityError), eng.begin() as c:
        _signal(c, "BUY")  # BUY and SHORT share one slot per strategy and stock
    _downgrade(eng, "0017")
    assert "direction" not in {c["name"] for c in inspect(eng).get_columns("positions")}
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM signals")).scalar() == 0
