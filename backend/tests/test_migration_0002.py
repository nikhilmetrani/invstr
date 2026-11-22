from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from invstr.db import make_engine, upgrade_to
from invstr.models import (
    Account,
    AccountSnapshot,
    AccountStrategy,
    CashEntry,
    Order,
    Position,
    Signal,
    SignalAction,
)


def _insert_plan1_rows(conn) -> None:
    for sql in [
        "INSERT INTO strategies (id, name, definition, active) VALUES (1, 'RSI 30/70', '{}', 1)",
        "INSERT INTO symbols (id, ticker, exchange, currency, name) VALUES (1, 'AAA', '', 'CAD', 'AAA')",
        "INSERT INTO symbols (id, ticker, exchange, currency, name) VALUES (2, 'BBB', '', 'CAD', 'BBB')",
        ("INSERT INTO cash_entries (date, currency, amount, kind, note) "
         "VALUES ('2026-11-20', 'CAD', '100000.00', 'DEPOSIT', '')"),
        ("INSERT INTO positions (id, strategy_id, symbol_id, shares, avg_cost, stop_price, opened_on, status) "
         "VALUES (1, 1, 1, 10, '5.0000', '4.5000', '2026-11-20', 'OPEN')"),
        ("INSERT INTO signals (id, run_date, strategy_id, symbol_id, side, close, rank_score, late, status) "
         "VALUES (1, '2026-11-20', 1, 1, 'BUY', '5.0000', 1.0, 0, 'ACTED')"),
        ("INSERT INTO signals (id, run_date, strategy_id, symbol_id, side, close, rank_score, late, status) "
         "VALUES (2, '2026-11-20', 1, 2, 'BUY', '6.0000', 0.5, 0, 'SKIPPED')"),
        ("INSERT INTO signals (id, run_date, strategy_id, symbol_id, side, close, rank_score, late, status, position_id) "
         "VALUES (3, '2026-11-20', 1, 1, 'SELL', '7.0000', 0.5, 0, 'NEW', 1)"),
        ("INSERT INTO trades (id, position_id, side, shares, price, currency, fill_date, reason, commission, fx_rate) "
         "VALUES (1, 1, 'BUY', 10, '5.0000', 'CAD', '2026-11-20', 'SIGNAL', '0', '1')"),
        ("INSERT INTO orders (id, strategy_id, symbol_id, side, signal_id, fill_on, status, note) "
         "VALUES (1, 1, 2, 'BUY', 2, '2026-11-23', 'PENDING', '')"),
        ("INSERT INTO account_snapshots (date, total_cad, net_deposits_cad, usd_cad, stale_fx) "
         "VALUES ('2026-11-20', '100000.00', '100000.00', '1.4', 0)"),
        "INSERT INTO settings (key, value) VALUES ('fx_charge_pct', '2.0')",
        "INSERT INTO settings (key, value) VALUES ('risk_pct', '1.5')",
        "INSERT INTO settings (key, value) VALUES ('starting_cash_cad', '50000')",
    ]:
        conn.execute(text(sql))


@pytest.fixture
def plan1_db(tmp_path):
    eng = make_engine(str(tmp_path / "plan1.db"))
    upgrade_to(eng, "0001")
    with eng.begin() as conn:
        _insert_plan1_rows(conn)
    upgrade_to(eng)
    with Session(eng) as session:
        yield session
    eng.dispose()


def test_plan1_data_moves_to_account_1(plan1_db):
    s = plan1_db
    acc = s.get(Account, 1)
    assert acc.name == "Paper account" and acc.fx_fee_kind == "PCT"
    assert acc.fx_fee_value == Decimal("2.0") and acc.risk_pct == Decimal("1.5")
    assert acc.concentration_pct == Decimal("10.0") and acc.stop_pct == Decimal(10)
    assert acc.commission_per_trade == Decimal(0)
    assert {r.account_id for r in s.scalars(select(CashEntry))} == {1}
    assert {r.account_id for r in s.scalars(select(Position))} == {1}
    assert s.scalar(select(AccountStrategy)).account_id == 1
    acted = s.scalar(select(SignalAction).where(SignalAction.status == "ACTED"))
    assert acted.account_id == 1 and s.get(Signal, acted.signal_id).status == "NEW"
    assert {x.status for x in s.scalars(select(SignalAction))} == {"ACTED", "SKIPPED"}
    assert {x.status for x in s.scalars(select(Signal))} == {"NEW"}
    o = s.scalar(select(Order))
    assert o.status == "CANCELLED" and "re-place" in o.note  # legacy auto-sized orders
    assert o.account_id == 1
    assert s.scalar(select(AccountSnapshot)).account_id == 1
    pos = s.scalar(select(Position))
    assert pos.source == "APP" and pos.stop_price == Decimal("4.5000")


def test_global_kv_rows_moved_off_settings(plan1_db):
    keys = {r[0] for r in plan1_db.execute(text("SELECT key FROM settings"))}
    assert keys == {"starting_cash_cad"}


def test_signal_partial_unique_indexes(plan1_db):
    s = plan1_db
    dup = text(
        "INSERT INTO signals (run_date, strategy_id, symbol_id, side, close, rank_score, late, status) "
        "VALUES ('2026-11-20', 1, 1, 'BUY', '5', 1.0, 0, 'NEW')"
    )
    with pytest.raises(Exception, match="UNIQUE"):
        s.execute(dup)
    s.rollback()


def test_failed_migration_rolls_back_ddl_and_can_retry(tmp_path):
    eng = make_engine(str(tmp_path / "bad.db"))
    upgrade_to(eng, "0001")
    with eng.connect() as conn:  # orphan FK: symbol 99 does not exist
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql(
            "INSERT INTO positions (id, strategy_id, symbol_id, shares, avg_cost, stop_price,"
            " opened_on, status) VALUES (1, NULL, 99, 1, '1', '1', '2026-11-20', 'OPEN')"
        )
        conn.commit()
    with pytest.raises(RuntimeError, match="foreign key"):
        upgrade_to(eng)
    with eng.connect() as conn:
        tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
        assert "accounts" not in tables and "signals_new" not in tables
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("DELETE FROM positions")
        conn.commit()
    upgrade_to(eng)
    with eng.connect() as conn:
        assert "accounts" in {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
    eng.dispose()
