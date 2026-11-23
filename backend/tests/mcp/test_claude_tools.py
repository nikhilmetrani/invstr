from datetime import datetime

from invstr.models import Order
from invstr.services.claude_actions import record_action
from tests.mcp.conftest import call, tool_names


def test_claude_scorecard_tool_on_an_empty_record(app, server):
    assert "claude_scorecard" in tool_names(server)
    err, out = call(server, "claude_scorecard")
    assert not err
    assert out["since"] is None
    assert out["positions"]["claude"]["closed"] == 0
    assert out["strategies"] == {"claude": [], "owner": [], "mixed": []}


def test_claude_scorecard_sees_claude_orders(app, server):
    with app.state.session_factory() as s:
        o = s.query(Order).first()
        o.created_by, o.created_at = "claude", datetime(2026, 11, 20, 9, 0)
        s.commit()
    err, out = call(server, "claude_scorecard")
    assert not err and out["since"] == "2026-11-20"


def test_claude_actions_tool_pages(app, server):
    with app.state.session_factory() as s:
        for i in range(3):
            record_action(s, tool="t", summary=f"S{i}", reason="r",
                          now=datetime(2026, 11, 23, 12, i))
        s.commit()
    err, out = call(server, "claude_actions", limit=2)
    assert not err and out["total"] == 3
    assert [a["summary"] for a in out["actions"]] == ["S2", "S1"]
    err, out = call(server, "claude_actions", limit=2, offset=2)
    assert [a["summary"] for a in out["actions"]] == ["S0"]
