from sqlalchemy import inspect

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade


def _columns(eng) -> set[str]:
    return {c["name"] for c in inspect(eng).get_columns("day_orders")}


def test_0011_adds_and_drops_day_order_reason(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0010")
    assert "reason" not in _columns(eng)
    upgrade_to(eng)
    assert "reason" in _columns(eng)
    _downgrade(eng, "0010")
    assert "reason" not in _columns(eng)
    eng.dispose()
