from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from alembic import command
from invstr.db import _BACKEND_DIR, make_engine, upgrade_to
from invstr.models import HoldingPlan, Order, PlanStep

TABLES = {"holding_plans", "plan_exits", "plan_steps", "plan_reviews", "plan_events"}


def _downgrade(eng, rev):
    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, rev)


def _tables(eng):
    with eng.connect() as c:
        return {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}


def test_upgrade_creates_tables_and_order_column(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0006")
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                       " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES"
                       " (1, 'Paper', '', '1', '10', '10', '0', 'PCT', '1.5')"))
        c.execute(text("INSERT INTO symbols (id, ticker, exchange, currency, name)"
                       " VALUES (1, 'AAA', '', 'CAD', 'AAA')"))
        c.execute(text("INSERT INTO orders (id, account_id, symbol_id, side, shares, order_type, tif,"
                       " stop_mode, fill_on, status, note) VALUES"
                       " (1, 1, 1, 'BUY', '5', 'MARKET', 'DAY', 'NONE', '2026-11-20', 'PENDING', '')"))
    upgrade_to(eng)
    assert TABLES <= _tables(eng)
    with Session(eng) as s:
        assert s.scalar(select(Order)).plan_step_id is None
        plan = HoldingPlan(account_id=1, symbol_id=1)
        s.add(plan)
        s.flush()
        step = PlanStep(plan_id=plan.id, position=0, amount_kind="SHARES", amount=1,
                        trigger={"kind": "EVENT", "text": "x"})
        s.add(step)
        s.flush()
        s.scalar(select(Order)).plan_step_id = step.id
        s.commit()


def test_downgrade_drops_tables_and_column(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng)
    _downgrade(eng, "0006")
    assert not TABLES & _tables(eng)
    with eng.connect() as c:
        assert "plan_step_id" not in {r[1] for r in c.execute(text("PRAGMA table_info(orders)"))}
