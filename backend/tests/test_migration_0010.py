from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, text

from alembic import command
from invstr.db import _BACKEND_DIR, make_engine, upgrade_to

NEW_TABLES = {"day_account_settings", "intraday_bars", "day_orders", "day_events", "day_scans",
              "day_replays"}


def _downgrade(eng, revision: str) -> None:
    cfg = AlembicConfig(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    with eng.connect() as conn:
        raw = conn.connection.driver_connection
        raw.isolation_level = None
        raw.execute("PRAGMA foreign_keys=OFF")
        raw.execute("BEGIN")
        with conn.begin():
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, revision)
        if raw.in_transaction:
            raw.execute("ROLLBACK")


def test_0010_up_and_down_keep_data(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0009")
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct,"
                       " stop_pct, commission_per_trade, fx_fee_kind, fx_fee_value, auto_trade)"
                       " VALUES (7, 'Old', '', '1', '10', '10', '0', 'PCT', '1.5', 0)"))
        c.execute(text("INSERT INTO strategies (id, name, definition, active, watchlist_ids,"
                       " archived) VALUES (3, 'Old S', '{}', 1, '[]', 0)"))
    upgrade_to(eng)
    insp = inspect(eng)
    assert NEW_TABLES <= set(insp.get_table_names())
    with eng.connect() as c:
        assert c.execute(text("SELECT kind FROM accounts WHERE id = 7")).scalar() == "INVESTING"
        assert c.execute(text("SELECT kind FROM strategies WHERE id = 3")).scalar() == "INVESTING"
    pos = {c["name"] for c in insp.get_columns("positions")}
    assert {"target_price", "opened_at"} <= pos
    assert "filled_at" in {c["name"] for c in insp.get_columns("trades")}

    _downgrade(eng, "0009")
    insp = inspect(eng)
    assert not NEW_TABLES & set(insp.get_table_names())
    assert "kind" not in {c["name"] for c in insp.get_columns("accounts")}
    with eng.connect() as c:
        assert c.execute(text("SELECT name FROM accounts WHERE id = 7")).scalar() == "Old"
