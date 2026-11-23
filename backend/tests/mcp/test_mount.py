from fastapi.testclient import TestClient

from invstr.mcp.server import build_mcp
from tests.mcp.conftest import make_app, tool_names


def _spa(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>spa</html>")
    return str(static)


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "0"}}}
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def test_off_is_404_and_spa_still_serves(tmp_path):
    app = make_app(tmp_path, mcp="off", static_dir=_spa(tmp_path))
    with TestClient(app) as c:
        assert c.post("/mcp", json=INIT, headers=HEADERS).status_code in (404, 405)
        assert c.get("/mcp").status_code == 200  # falls to the SPA
        assert "spa" in c.get("/accounts").text


def test_read_mode_serves_initialize_over_http_at_exactly_mcp(tmp_path):
    app = make_app(tmp_path, mcp="read", static_dir=_spa(tmp_path))
    with TestClient(app, base_url="http://192.168.1.50:8000") as c:  # a NAS host name
        r = c.post("/mcp", json=INIT, headers=HEADERS)
        assert r.status_code == 200, r.text
        body = r.text
        assert "serverInfo" in body
        assert "spa" in c.get("/accounts").text
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        r = c.post("/mcp", json=call, headers=HEADERS)
        assert r.status_code == 200 and "list_accounts" in r.text
        assert "create_" not in r.text and "place_" not in r.text


def test_read_mode_hides_write_tools_and_off_builds_nothing(tmp_path):
    app = make_app(tmp_path, mcp="read")
    assert "get_account" in tool_names(build_mcp(app.state, "read"))
    assert not any(n.startswith(("place_", "create_", "confirm_"))
                   for n in tool_names(build_mcp(app.state, "read")))


def test_requests_with_an_origin_header_are_refused(tmp_path):
    """Browsers send Origin; mcp-remote does not. A web page must not drive the tools."""
    app = make_app(tmp_path, mcp="write", static_dir=_spa(tmp_path))
    with TestClient(app, base_url="http://192.168.1.50:8000") as c:
        r = c.post("/mcp", json=INIT, headers={**HEADERS, "Origin": "http://192.168.1.50:8000"})
        assert r.status_code == 403
        r = c.post("/mcp/", json=INIT, headers={**HEADERS, "Origin": "http://evil.example"})
        assert r.status_code == 403
        assert c.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        # the web app itself is unaffected
        assert c.get("/api/accounts", headers={"Origin": "http://192.168.1.50:8000"}).status_code == 200


def test_well_known_paths_are_404_not_the_spa(tmp_path):
    app = make_app(tmp_path, mcp="read", static_dir=_spa(tmp_path))
    with TestClient(app) as c:
        assert c.get("/.well-known/oauth-authorization-server").status_code == 404
        assert c.get("/.well-known/oauth-protected-resource/mcp").status_code == 404
        assert "spa" in c.get("/accounts").text
