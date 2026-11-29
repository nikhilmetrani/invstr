import pytest

from tests.api.test_api import make_client


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def _settings(client, account_id):
    out = client.get(f"/api/accounts/{account_id}/settings").json()
    del out["name"], out["platform"]
    return out


def test_investing_defaults_match_a_new_account(client):
    # account 1 is the template: a changed setting there shows in the defaults
    assert client.patch("/api/accounts/1", json={"stop_pct": "7.5"}).status_code == 200
    r = client.get("/api/accounts/defaults?kind=INVESTING")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["day_settings"] is None
    assert body["settings"]["stop_pct"] == "7.5"
    assert body["settings"]["strategy_ids"], "investing starts with the RSI strategy"
    acc = client.post("/api/accounts", json={"name": "Fresh"}).json()
    assert body["settings"] == _settings(client, acc["id"])


def test_day_defaults_match_a_new_account(client):
    body = client.get("/api/accounts/defaults?kind=DAY").json()
    assert body["settings"]["risk_pct"] == "0.5"
    assert body["settings"]["scan_on"] is True and body["settings"]["strategy_ids"] == []
    acc = client.post("/api/accounts", json={"name": "Day", "kind": "DAY"}).json()
    assert body["settings"] == _settings(client, acc["id"])
    assert body["day_settings"] == client.get(f"/api/accounts/{acc['id']}/day-settings").json()


@pytest.mark.parametrize("kind", ["REPLAY", "nope"])
def test_defaults_refuse_other_kinds(client, kind):
    assert client.get(f"/api/accounts/defaults?kind={kind}").status_code == 422
