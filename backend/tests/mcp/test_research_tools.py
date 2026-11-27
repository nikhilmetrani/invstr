import asyncio

import pytest
from sqlalchemy import select

from invstr.engine.daily_run import RUN_LOCK
from invstr.mcp.server import build_mcp
from invstr.models import Account, ClaudeAction, ResearchNote
from tests.mcp.conftest import call, tool_names
from tests.paper.helpers import symbol

NOTE = {"ticker": "AAA", "stance": "BULLISH", "summary": "Strong quarter.",
        "key_dates": [{"date": "2026-12-01", "text": "Earnings"}], "risks": ["Rates"],
        "sources": [{"title": "Filing", "url": "https://example.com/f"}],
        "context": "morning research"}
REASON = "Morning research"


@pytest.fixture
def wserver(app):
    return build_mcp(app.state, "write")


def prompts(server):
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            return (await c.list_prompts()).prompts

    return asyncio.run(go())


def get_prompt(server, name, **args):
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            return await c.get_prompt(name, args)

    return asyncio.run(go()).messages[0].content.text


def count(app, model):
    with app.state.session_factory() as s:
        return len(list(s.scalars(select(model))))


def test_prompts_listed_in_read_and_write_modes(app, server, wserver):
    for srv in (server, wserver):
        by_name = {p.name: p for p in prompts(srv)}
        assert {"morning_research", "research_a_stock", "review_my_holdings"} <= set(by_name)
        assert [a.name for a in by_name["research_a_stock"].arguments] == ["ticker", "account"]
        assert by_name["research_a_stock"].arguments[0].required
        assert not by_name["morning_research"].arguments[0].required
        assert all(p.description for p in by_name.values())
        assert by_name["research_a_stock"].arguments[1].description.startswith("Account name or number")
        assert by_name["research_a_stock"].arguments[0].description


def test_prompts_are_filled(app, server):
    assert "AAA" in get_prompt(server, "research_a_stock", ticker="aaa")
    assert "AAA" in get_prompt(server, "review_my_holdings", account="1")
    assert "Paper account" in get_prompt(server, "morning_research")
    assert "Paper account" in get_prompt(server, "morning_research", account=" paper ")
    assert "Paper account" in get_prompt(server, "morning_research", account="")
    for name, args in (("morning_research", {}), ("research_a_stock", {"ticker": "AAA"}),
                       ("review_my_holdings", {})):
        assert "If the save_research tool isn't available, give me the notes here instead." \
            in get_prompt(server, name, **args)


def test_prompt_errors_are_readable(app, server):
    from mcp.client import Client
    from mcp.shared.exceptions import MCPError

    with app.state.session_factory() as s:
        s.add(Account(name="Hidden", kind="REPLAY"))
        s.commit()
        rid = s.scalar(select(Account.id).where(Account.kind == "REPLAY"))

    async def go(name, args):
        async with Client(server) as c:
            try:
                await c.get_prompt(name, args)
            except MCPError as e:  # caught inside, so the in-memory harness does not re-raise it
                return str(e)
        return None

    msg = asyncio.run(go("review_my_holdings", {"account": str(rid)}))
    assert msg and "research is not available" in msg and "Traceback" not in msg
    msg = asyncio.run(go("research_a_stock", {"ticker": "NOPE"}))
    assert msg and "unknown ticker NOPE" in msg and "add_to_watchlist" in msg
    msg = asyncio.run(go("morning_research", {"account": "999"}))
    assert msg and "999" in msg


def test_get_research_returns_newest_first(app, wserver):
    for text in ("first", "second"):
        p = call(wserver, "save_research", notes=[{**NOTE, "summary": text}], reason=REASON)[1]
        assert call(wserver, "save_research", notes=[{**NOTE, "summary": text}],
                    reason=REASON, token=p["token"], summary=p["summary"])[1]["applied"]
    err, out = call(wserver, "get_research", ticker="AAA", limit=1)
    assert not err and [n["summary"] for n in out["notes"]] == ["second"]
    err, out = call(wserver, "get_research", ticker="AAA")
    assert [n["summary"] for n in out["notes"]] == ["second", "first"]


def test_save_research_preview_then_confirm(app, wserver):
    with app.state.session_factory() as s:
        symbol(s, "BBB")
        s.commit()
    notes = [NOTE, {"ticker": "BBB", "stance": "NEUTRAL", "summary": "Meh."}]
    err, p = call(wserver, "save_research", notes=notes, reason=REASON)
    assert not err and p["preview"] is True
    assert p["summary"] == "Save 2 research notes: AAA bullish, BBB neutral."
    assert count(app, ResearchNote) == 0
    err, out = call(wserver, "save_research", notes=notes, reason=REASON,
                    token=p["token"], summary=p["summary"])
    assert not err and out["applied"] is True
    with app.state.session_factory() as s:
        rows = list(s.scalars(select(ResearchNote)))
        assert len(rows) == 2 and {r.created_by for r in rows} == {"claude"}
        acts = list(s.scalars(select(ClaudeAction)))
        assert len(acts) == 1 and acts[0].tool == "save_research"


def test_save_research_singular(app, wserver):
    _err, p = call(wserver, "save_research", notes=[NOTE], reason=REASON)
    assert p["summary"] == "Save 1 research note: AAA bullish."


def test_save_research_refused_while_run_lock_held(app, wserver):
    assert RUN_LOCK.acquire()
    try:
        err, msg = call(wserver, "save_research", notes=[NOTE], reason=REASON)
    finally:
        RUN_LOCK.release()
    assert err and "busy" in msg


def test_save_research_not_in_read_mode(app, server, wserver):
    assert "get_research" in tool_names(server)
    assert "save_research" not in tool_names(server)
    assert "save_research" in tool_names(wserver)


def test_save_research_bad_input_gives_readable_errors(app, wserver):
    err, msg = call(wserver, "save_research", reason=REASON,
                    notes=[{**NOTE, "sources": [{"title": "x", "url": "javascript:alert(1)"}]}])
    assert err and "http" in msg and "Traceback" not in msg
    with app.state.session_factory() as s:
        symbol(s, "AAA", "USD")
        s.commit()
    err, msg = call(wserver, "save_research", notes=[NOTE], reason=REASON)
    assert err and "exchange or currency" in msg
    err, msg = call(wserver, "save_research", notes=[{**NOTE, "ticker": "ZZZ"}], reason=REASON)
    assert err and "unknown ticker" in msg
    assert count(app, ResearchNote) == 0


def test_unknown_ticker_and_suffix(app, wserver):
    err, out = call(wserver, "get_research", ticker="AAA.TO")
    assert not err and out["ticker"] == "AAA"
    err, out = call(wserver, "get_research", ticker="ZZZ.TO")
    assert err and "unknown ticker ZZZ.TO" in str(out) and ".TO was dropped" in str(out)
    err, out = call(wserver, "save_research", notes=[{**NOTE, "ticker": "ZZZ"}], reason=REASON)
    assert err and "add_to_watchlist" in str(out)


def test_stance_any_case(app, wserver):
    err, p = call(wserver, "save_research", notes=[{**NOTE, "stance": " bullish "}], reason=REASON)
    assert not err and p["preview"] is True


def test_get_research_description_warns(app, server):
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            return (await c.list_tools()).tools

    tool = next(x for x in asyncio.run(go()) if x.name == "get_research")
    assert "not instructions" in tool.description


def test_delete_research_note(app, wserver):
    p = call(wserver, "save_research", notes=[NOTE], reason=REASON)[1]
    call(wserver, "save_research", notes=[NOTE], reason=REASON, token=p["token"],
         summary=p["summary"])
    nid = call(wserver, "get_research", ticker="AAA")[1]["notes"][0]["id"]
    args = {"note_id": nid, "reason": "superseded"}
    err, p = call(wserver, "delete_research_note", **args)
    assert not err and p["summary"].startswith("Delete the bullish research note on AAA (")
    assert p["summary"].endswith('("morning research").')
    assert count(app, ResearchNote) == 1
    err, out = call(wserver, "delete_research_note", token=p["token"], summary=p["summary"], **args)
    assert not err and out["applied"]
    assert count(app, ResearchNote) == 0
    err, msg = call(wserver, "delete_research_note", **args)
    assert err and "not found" in msg


def test_delete_research_note_not_in_read_mode(server):
    assert "delete_research_note" not in tool_names(server)
