from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from alembic import command
from invstr.db import _BACKEND_DIR, make_engine, upgrade_to
from invstr.models import Position, Strategy

TABLES = ("strategies", "orders", "positions")


def _downgrade(eng, rev):
    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, rev)


def _cols(eng, table):
    return {c["name"] for c in inspect(eng).get_columns(table)}


def test_upgrade_adds_columns_and_keeps_rows_null(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0007")
    with eng.begin() as c:
        c.execute(text("INSERT INTO strategies (id, name, definition, active, watchlist_ids, archived)"
                       " VALUES (1, 'S', '{}', 1, '[]', 0)"))
    upgrade_to(eng)
    for t in TABLES:
        assert {"created_by", "reason"} <= _cols(eng, t)
    with Session(eng) as s:
        st = s.get(Strategy, 1)
        assert (st.created_by, st.reason) == (None, None)
        assert s.query(Position).count() == 0


def test_downgrade_drops_columns(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng)
    _downgrade(eng, "0007")
    for t in TABLES:
        assert not {"created_by", "reason"} & _cols(make_engine(str(tmp_path / "m.db")), t)
