import pytest

from invstr.services import outside
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import symbol


@pytest.fixture(autouse=True)
def _reset():
    yield
    outside.wait_idle()
    outside.set_fetchers(None)


def test_outside_route_loading_then_ok(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA").id
        s.commit()
    outside.set_fetchers({"company": lambda sym: {"sector": "Tech"}})
    r = client.get(f"/api/stocks/{sid}/outside?part=company")
    assert r.status_code == 202 and r.json() == {"status": "loading"}
    outside.wait_idle()
    r = client.get(f"/api/stocks/{sid}/outside?part=company")
    assert r.status_code == 200 and r.json()["data"] == {"sector": "Tech"}


def test_outside_route_404_and_422(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA").id
        s.commit()
    assert client.get("/api/stocks/9999/outside?part=company").status_code == 404
    assert client.get(f"/api/stocks/{sid}/outside?part=bogus").status_code == 422
    assert client.get(f"/api/stocks/{sid}/outside").status_code == 422


def test_bars_route(client):  # noqa: F811
    with db(client) as s:
        sid = symbol(s, "AAA", "USD").id
        s.commit()
    assert client.get("/api/stocks/9999/bars?range=1W").status_code == 404
    assert client.get(f"/api/stocks/{sid}/bars?range=7Y").status_code == 422
    r = client.get(f"/api/stocks/{sid}/bars?range=1W")
    assert r.status_code == 200 and r.json() == {"range": "1W", "bars": [], "marks": [], "available": []}
