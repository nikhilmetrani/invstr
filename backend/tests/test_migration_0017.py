from sqlalchemy import inspect

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade


def test_0017_up_and_down(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0016")
    assert "outside_cache" not in inspect(eng).get_table_names()
    upgrade_to(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("outside_cache")}
    assert cols == {"symbol_id", "part", "payload", "fetched_at", "ok"}
    _downgrade(eng, "0016")
    assert "outside_cache" not in inspect(eng).get_table_names()
