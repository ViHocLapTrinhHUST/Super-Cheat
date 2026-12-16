import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer test-token"}


def events(resp):
    out = []
    for block in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_health_needs_no_token():
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_ask_requires_token():
    assert client.post("/api/v1/ask", json={"question": "hi"}).status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert client.post("/api/v1/ask", json={"question": "hi"}, headers=bad).status_code == 401


def test_US_02_AC1_streams_deltas_then_done():
    r = client.post("/api/v1/ask", json={"question": "REST vs GraphQL"}, headers=AUTH)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    ev = events(r)
    kinds = [k for k, _ in ev]
    assert kinds[0] == "delta" and kinds[-1] == "done"
    assert kinds.count("delta") >= 2
    done = ev[-1][1]
    assert done["model"] == "mock"
    assert done["first_token_ms"] < 2000


def test_US_02_AC2_invalid_key_returns_error_event():
    ev = events(client.post("/api/v1/ask", json={"question": "error:key"}, headers=AUTH))
    assert ev[-1] == ("error", {"code": "KEY_INVALID", "message": "API key không hợp lệ (mock)."})


def test_empty_question_rejected():
    assert client.post("/api/v1/ask", json={"question": ""}, headers=AUTH).status_code == 422
