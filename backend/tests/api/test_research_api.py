from datetime import date

import pytest

from invstr.accounts import create_account
from invstr.models import HoldingPlan, ResearchNote, Symbol
from invstr.services import research
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import hold, symbol


def note(ticker="AAA", **kw):
    return {"ticker": ticker, "stance": "BULLISH", "summary": "Solid quarter.",
            "key_dates": [{"date": "2026-12-01", "text": "Earnings"}], "risks": ["Rates"],
            "sources": [{"title": "Wire", "url": "https://example.com/a"}],
            "context": "morning research", **kw}


def mk(client, *tickers):  # noqa: F811
    with db(client) as s:
        ids = [symbol(s, t).id for t in tickers]
        s.commit()
    return ids


def add(client, notes, reason="r"):  # noqa: F811
    with db(client) as s:
        rows = research.add_notes(s, notes, reason=reason)
        s.commit()
        return [r.id for r in rows]


@pytest.mark.parametrize("bad", [
    {"summary": ""}, {"summary": "x" * 1201}, {"stance": "UP"}, {"context": "c" * 81},
    {"key_dates": [{"date": "2026-12-01", "text": "t"}] * 11}, {"risks": ["r"] * 11},
    {"sources": [{"title": "t", "url": "https://e.com"}] * 11},
    {"key_dates": [{"date": "12/01/2026", "text": "t"}]},
    {"sources": [{"title": "t", "url": "javascript:alert(1)"}]},
    {"sources": [{"title": "t", "url": "ftp://e.com/x"}]},
    {"sources": [{"title": "t", "url": "https://e.com/a b"}]},
    {"sources": [{"title": "t", "url": "https://e.com/a\nb"}]},
])
def test_validation_rejects(client, bad):  # noqa: F811
    mk(client, "AAA")
    with db(client) as s, pytest.raises(ValueError):
        research.add_notes(s, [note(**bad)], reason="r")


def test_limits_accepted_at_edge(client):  # noqa: F811
    mk(client, "AAA")
    add(client, [note(summary="x" * 1200, context="c" * 80, risks=["r"] * 10,
                      key_dates=[{"date": "2026-12-01", "text": "t"}] * 10,
                      sources=[{"title": "t", "url": "http://e.com"}] * 10)])


def test_note_counts_and_unknown_ticker(client):  # noqa: F811
    mk(client, "AAA")
    with db(client) as s:
        with pytest.raises(ValueError):
            research.add_notes(s, [], reason="r")
        with pytest.raises(ValueError):
            research.add_notes(s, [note()] * 21, reason="r")
        with pytest.raises(ValueError, match="ZZZ"):
            research.add_notes(s, [note(), note("ZZZ")], reason="r")
        assert s.query(ResearchNote).count() == 0


def test_ambiguous_ticker(client):  # noqa: F811
    with db(client) as s:
        s.add_all([Symbol(ticker="ABC", currency="CAD", exchange="TSX", name="A"),
                   Symbol(ticker="ABC", currency="USD", exchange="NYSE", name="A")])
        s.commit()
        with pytest.raises(ValueError, match=r"ABC matches ABC \(TSX, CAD\) and ABC \(NYSE, USD\)"
                                             r"; give the exchange or currency"):
            research.add_notes(s, [note("ABC")], reason="r")
        rows = research.add_notes(s, [note("ABC", currency="USD")], reason="r")
        assert s.get(Symbol, rows[0].symbol_id).exchange == "NYSE"
        assert rows[0].created_by == "claude" and rows[0].reason == "r"


def test_latest_history_delete(client):  # noqa: F811
    a, b, c = mk(client, "AAA", "BBB", "CCC")
    first, = add(client, [note("AAA", summary="old")])
    second, _other = add(client, [note("AAA", summary="new", stance="BEARISH"), note("BBB")])
    r = client.get(f"/api/research/latest?symbol_ids={a},{b},{c}")
    assert r.status_code == 200
    got = r.json()
    assert set(got) == {str(a), str(b)}
    assert got[str(a)]["summary"] == "new" and got[str(a)]["ticker"] == "AAA"
    assert got[str(a)]["created_at"].endswith("+00:00")
    assert set(got[str(a)]) == {"id", "symbol_id", "ticker", "created_at", "stance", "summary",
                                "key_dates", "risks", "sources", "context", "created_by",
                                "reason"}
    assert client.get("/api/research/latest").json() == {}
    hist = client.get(f"/api/symbols/{a}/research").json()
    assert [n["id"] for n in hist] == [second, first]
    assert client.get("/api/symbols/999/research").status_code == 404
    assert client.delete(f"/api/research/{second}").status_code == 204
    assert client.delete(f"/api/research/{second}").status_code == 404
    assert client.get(f"/api/research/latest?symbol_ids={a}").json()[str(a)]["summary"] == "old"


def test_request_text(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "AAA")
        hold(s, sym, 10, "40")
        s.add(HoldingPlan(account_id=1, symbol_id=sym.id, exit_price="35"))
        other = symbol(s, "BBB")
        s.commit()
        sid, oid = sym.id, other.id
    text = client.get(f"/api/research/request?symbol_id={sid}&account_id=1").json()["text"]
    assert "AAA" in text and "10" in text and "40" in text and "exit price 35" in text
    assert "save_research" in text
    plain = client.get(f"/api/research/request?symbol_id={oid}").json()["text"]
    assert "BBB" in plain and "held:" not in plain
    assert client.get("/api/research/request?symbol_id=999").status_code == 404


def test_prompts(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "AAA")
        hold(s, sym, 5, "10")
        s.commit()
        morning = research.prompt_morning(s, None, date(2026, 11, 25))
        review = research.prompt_review(s, None)
        assert "AAA" in morning and "Holdings" in morning and "save_research" in morning
        assert "AAA" in review and "save_research" in review
        s.add(Symbol(ticker="AAA", currency="USD", exchange="NYSE", name="A"))
        s.commit()
        prompt = research.stock_prompt(s, "aaa")
        assert "AAA (-, CAD)" in prompt and "AAA (NYSE, USD)" in prompt
        assert "which listing" in prompt
        with pytest.raises(ValueError):
            research.stock_prompt(s, "NOPE")


def test_request_text_only_for_investing_accounts(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "AAA")
        day = create_account(s, "Day", kind="DAY")
        rep = create_account(s, "Rep", kind="REPLAY")
        hold(s, sym, 7, "40", account_id=rep.id)
        s.commit()
        sid, day_id, rep_id = sym.id, day.id, rep.id
    assert client.get(f"/api/research/request?symbol_id={sid}&account_id={day_id}").status_code == 422
    r = client.get(f"/api/research/request?symbol_id={sid}&account_id={rep_id}")
    assert r.status_code == 422 and "held:" not in r.text
    assert client.get(f"/api/research/request?symbol_id={sid}&account_id=999").status_code == 404
