from invstr.accounts import create_account
from invstr.models import Symbol
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import hold, symbol

EVENT = {"kind": "EVENT", "text": "Earnings beat"}
BASE = "/api/accounts/1/plans"


def mk(client, ticker="AAA", account=1):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, ticker)
        s.commit()
        sid = sym.id
    r = client.post(f"/api/accounts/{account}/plans", json={"symbol_id": sid})
    assert r.status_code == 201, r.text
    return sid, r.json()


def full_body(**kw):
    return {"max_value_cad": "5000", "max_loss_cad": "800", "exit_price": "42.5",
            "exits": [{"text": "Lost the contract"}],
            "steps": [{"amount_kind": "SHARES", "amount": "10", "trigger": EVENT}],
            "reviews": [{"on": "2026-12-01", "note": "q4"}], **kw}


def test_crud_round_trip(client):  # noqa: F811
    sid, plan = mk(client)
    assert plan["ticker"] == "AAA" and plan["symbol_id"] == sid
    assert plan["shares"] == "0" and plan["value_cad"] == "0.00"
    assert [e["kind"] for e in plan["events"]] == ["CREATED"]
    r = client.put(f"{BASE}/{plan['id']}", json=full_body())
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["max_value_cad"] == "5000" or p["max_value_cad"].startswith("5000")
    assert p["exits"][0]["text"] == "Lost the contract" and p["exits"][0]["id"]
    assert p["steps"][0]["status"] == "WAITING" and p["reviews"][0]["done_on"] is None
    assert p["room_cad"] == "5000.00"
    assert client.get(f"{BASE}/{plan['id']}").json() == p
    assert [x["id"] for x in client.get(BASE).json()] == [plan["id"]]
    # events newest first
    ids = [e["id"] for e in p["events"]]
    assert ids == sorted(ids, reverse=True)
    assert client.delete(f"{BASE}/{plan['id']}").status_code == 204
    assert client.get(BASE).json() == []
    assert client.get(f"{BASE}/{plan['id']}").status_code == 404


def test_actions(client):  # noqa: F811
    _, plan = mk(client)
    pid = plan["id"]
    p = client.put(f"{BASE}/{pid}", json=full_body(steps=[
        {"amount_kind": "SHARES", "amount": "10", "trigger": EVENT},
        {"amount_kind": "SHARES", "amount": "5", "trigger": EVENT}])).json()
    ex, (s1, s2), rv = p["exits"][0]["id"], p["steps"], p["reviews"][0]["id"]
    r = client.post(f"{BASE}/{pid}/exits/{ex}/hit", json={"hit": True})
    assert r.status_code == 200 and r.json()["exits"][0]["hit_on"] is not None
    r = client.post(f"{BASE}/{pid}/exits/{ex}/hit", json={"hit": False})
    assert r.json()["exits"][0]["hit_on"] is None
    r = client.post(f"{BASE}/{pid}/steps/{s1['id']}/event")
    assert r.json()["steps"][0]["status"] == "READY"
    r = client.post(f"{BASE}/{pid}/steps/{s2['id']}/skip")
    assert r.json()["steps"][1]["status"] == "SKIPPED"
    assert any(i["kind"] == "STEP" for i in r.json()["attention"])
    r = client.post(f"{BASE}/{pid}/reviews/{rv}/close", json={"outcome": "held"})
    assert r.json()["reviews"][0]["outcome"] == "held"
    assert r.json()["reviews"][0]["done_on"] is not None


def test_error_codes(client):  # noqa: F811
    sid, plan = mk(client)
    pid = plan["id"]
    assert client.post(BASE, json={"symbol_id": sid}).status_code == 409  # exists
    assert client.post(BASE, json={"symbol_id": 999}).status_code == 404
    assert client.get("/api/accounts/99/plans").status_code == 404
    assert client.put(f"{BASE}/{pid}", json={"max_value_cad": "-1"}).status_code == 422
    assert client.put(f"{BASE}/999", json={}).status_code == 404
    assert client.delete(f"{BASE}/999").status_code == 404
    assert client.post(f"{BASE}/{pid}/exits/999/hit", json={"hit": True}).status_code == 404
    assert client.post(f"{BASE}/{pid}/reviews/999/close",
                       json={"outcome": "x"}).status_code == 404
    p = client.put(f"{BASE}/{pid}", json=full_body(steps=[
        {"amount_kind": "SHARES", "amount": "10",
         "trigger": {"kind": "DATE", "on": "2026-12-01"}}])).json()
    step_id = p["steps"][0]["id"]
    # only an event step is ticked -> 422
    assert client.post(f"{BASE}/{pid}/steps/{step_id}/event").status_code == 422
    # a locked (skipped is fine; done is locked) step: mark via DB
    from invstr.models import PlanStep
    with db(client) as s:
        s.get(PlanStep, step_id).status = "DONE"
        s.commit()
    assert client.post(f"{BASE}/{pid}/steps/{step_id}/skip").status_code == 409
    assert client.put(f"{BASE}/{pid}", json=full_body(steps=[])).status_code == 409
    rv = p["reviews"][0]["id"]
    client.post(f"{BASE}/{pid}/reviews/{rv}/close", json={"outcome": "ok"})
    assert client.post(f"{BASE}/{pid}/reviews/{rv}/close",
                       json={"outcome": "again"}).status_code == 409


def test_other_account_is_404(client):  # noqa: F811
    with db(client) as s:
        acct = create_account(s, name="Other")
        s.commit()
        other = acct.id
    _, plan = mk(client, "BBB", account=other)
    pid = plan["id"]
    assert client.get(f"{BASE}/{pid}").status_code == 404
    assert client.put(f"{BASE}/{pid}", json={}).status_code == 404
    assert client.delete(f"{BASE}/{pid}").status_code == 404
    assert client.post(f"{BASE}/{pid}/exits/1/hit", json={"hit": True}).status_code == 404
    assert client.post(f"{BASE}/{pid}/steps/1/event").status_code == 404
    assert client.post(f"{BASE}/{pid}/steps/1/skip").status_code == 404
    assert client.post(f"{BASE}/{pid}/reviews/1/close", json={"outcome": "x"}).status_code == 404
    assert client.get(BASE).json() == []
    assert client.get(f"/api/accounts/{other}/plans/{pid}").status_code == 200


def test_dashboard_has_attention_and_symbol_ids(client):  # noqa: F811
    d = client.get("/api/accounts/1/dashboard").json()
    assert d["plan_attention"] == [] and d["plan_symbol_ids"] == []
    sid, plan = mk(client)
    client.put(f"{BASE}/{plan['id']}", json=full_body(steps=[
        {"amount_kind": "SHARES", "amount": "10", "trigger": EVENT}]))
    st = client.get(f"{BASE}/{plan['id']}").json()["steps"][0]["id"]
    client.post(f"{BASE}/{plan['id']}/steps/{st}/event")
    d = client.get("/api/accounts/1/dashboard").json()
    assert d["plan_symbol_ids"] == [sid]
    assert [i["plan_id"] for i in d["plan_attention"]] == [plan["id"]]


def test_unknown_field_is_422_and_shares_are_trimmed(client):  # noqa: F811
    _, plan = mk(client)
    r = client.put(f"{BASE}/{plan['id']}", json=full_body(bogus=1))
    assert r.status_code == 422
    with db(client) as s:
        hold(s, s.get(Symbol, plan["symbol_id"]), 10, "50")
        s.commit()
    assert client.get(f"{BASE}/{plan['id']}").json()["shares"] == "10"


def test_templates_fill_from_the_holding_and_save(client):  # noqa: F811
    from tests.paper.helpers import FRI, bar, load_bars
    with db(client) as s:
        sym = symbol(s, "NV")
        hold(s, sym, 100, "152", account_id=1)
        load_bars(s, sym, [bar(FRI, 125.0)])
        s.commit()
        sid = sym.id
    assert client.get(f"{BASE}/templates", params={"symbol_id": 999}).status_code == 404
    rows = client.get(f"{BASE}/templates", params={"symbol_id": sid}).json()
    assert [r["key"] for r in rows] == ["hold", "confirmation", "schedule", "events", "mixed"]
    by = {r["key"]: r["body"] for r in rows}
    assert (by["hold"]["max_value_cad"], by["hold"]["max_loss_cad"], by["hold"]["exit_price"]) == (
        "12500.00", "3800.00", "114.0000")
    assert by["hold"]["steps"] == []
    assert [st["amount"] for st in by["confirmation"]["steps"]] == ["25.0000", "25.0000"]
    assert by["confirmation"]["exit_price"] == "100.0000"
    assert [st["trigger"]["on"] for st in by["schedule"]["steps"]] == [
        "2026-12-21", "2027-01-20", "2027-02-19"]
    assert by["schedule"]["max_value_cad"] == "25000.00"
    assert [st["trigger"]["kind"] for st in by["mixed"]["steps"]] == ["RULES", "EVENT"]
    plan = client.post(BASE, json={"symbol_id": sid}).json()
    for r in rows:  # every template is a valid plan body
        resp = client.put(f"{BASE}/{plan['id']}", json=r["body"])
        assert resp.status_code == 200, (r["key"], resp.text)


def test_templates_need_shares_and_a_price(client):  # noqa: F811
    sid, _ = mk(client)  # no holding, no bars
    assert client.get(f"{BASE}/templates", params={"symbol_id": sid}).json() == []
