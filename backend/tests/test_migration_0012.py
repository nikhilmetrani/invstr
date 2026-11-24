from sqlalchemy import inspect

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade

STEP = {"step_done", "step_total", "step_started_at", "stop_requested"}


def test_0012_adds_replay_progress_and_daily_prices_and_drops_them(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0011")
    assert not STEP & {c["name"] for c in inspect(eng).get_columns("day_replays")}
    upgrade_to(eng)
    assert STEP <= {c["name"] for c in inspect(eng).get_columns("day_replays")}
    assert "day_daily_bars" in inspect(eng).get_table_names()
    _downgrade(eng, "0011")
    assert not STEP & {c["name"] for c in inspect(eng).get_columns("day_replays")}
    assert "day_daily_bars" not in inspect(eng).get_table_names()
    eng.dispose()
