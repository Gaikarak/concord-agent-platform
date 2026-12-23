import pytest
from fastapi.testclient import TestClient

from concord.api import create_app


@pytest.fixture
def client(make):
    return TestClient(create_app(make()))


def test_end_to_end_over_http(client):
    r = client.post(
        "/api/runs", json={"text": "Our batch records are kept for 6 months after expiry. Are we compliant?"}
    ).json()
    assert r["waiting_on"] == ["await_decision"]
    pending = client.get("/api/approvals").json()
    assert len(pending) == 1
    bad = client.post(
        f"/api/approvals/{pending[0]['approval_id']}/decide", json={"user": "intern", "approve": True}
    )
    assert bad.status_code == 403
    ok = client.post(
        f"/api/approvals/{pending[0]['approval_id']}/decide", json={"user": "demo-reviewer", "approve": True}
    ).json()
    assert ok["status"] == "finding_filed"
    assert (
        client.post(
            f"/api/approvals/{pending[0]['approval_id']}/decide",
            json={"user": "demo-reviewer", "approve": True},
        ).status_code
        == 409
    )
    assert client.get("/api/findings").json()[0]["status"] == "open"
    assert client.get("/api/audit").json()["chain_valid"] is True
    assert client.get(f"/api/runs/{r['run_id']}").json()["status"] == "finding_filed"


def test_validation_and_headers(client):
    assert client.post("/api/runs", json={"text": "hi"}).status_code == 422
    assert client.get("/api/runs/nope").status_code == 404
    h = client.get("/").headers
    assert "default-src 'self'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"


def test_components_and_stats(client):
    comps = client.get("/api/components").json()
    assert len(comps) == 9 and all(c["commit"] for c in comps)
    assert client.get("/api/stats").json()["mcp_tools"] == {
        "reader": ["list_tables", "describe_table", "query"],
        "writer": ["query", "execute"],
    }
    assert client.get("/health").json()["status"] == "ok"


def test_rate_limit(make):
    c = TestClient(create_app(make(rate_per_minute=3)))
    codes = [
        c.post("/api/runs", json={"text": "How long must batch records be retained?"}).status_code
        for _ in range(6)
    ]
    assert 429 in codes and codes[0] == 200


def test_gate_error_status_table():
    """Every message the vendored gate can raise maps to the intended HTTP status."""
    from concord.api import gate_error_status

    assert gate_error_status("unknown approval") == 404
    assert gate_error_status("U_BOB is not an authorised approver") == 403
    assert gate_error_status("already approved") == 409
    assert gate_error_status("already rejected") == 409
    assert gate_error_status("approval expired") == 409
    assert gate_error_status("lost race: already decided") == 409


def test_page_and_its_modules_are_served(client):
    page = client.get("/").text
    assert 'type="module" src="/static/app.js"' in page
    for name in ("app.js", "scene.js", "stage.js", "signature.css", "app.css"):
        assert client.get(f"/static/{name}").status_code == 200, name
    assert "max-age" in client.get("/static/vendor/three-kit.js").headers["cache-control"]
