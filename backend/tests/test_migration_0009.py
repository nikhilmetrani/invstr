from sqlalchemy import inspect

from invstr.db import make_engine, upgrade_to


def test_creates_claude_actions(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0008")
    assert "claude_actions" not in inspect(eng).get_table_names()
    upgrade_to(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("claude_actions")}
    assert cols == {"id", "created_at", "tool", "summary", "reason", "account_id",
                    "strategy_id", "plan_id"}
