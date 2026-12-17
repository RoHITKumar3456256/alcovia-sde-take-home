import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset(client):
    """Every test starts from the pristine dataset + empty action log."""
    resp = client.post("/reset")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    yield


def call(client, tool, caller_id, role, args=None):
    resp = client.post(
        f"/tools/{tool}",
        json={"caller_id": caller_id, "role": role, "args": args or {}},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def call_ok(client, tool, caller_id, role, args=None):
    body = call(client, tool, caller_id, role, args)
    assert body["ok"] is True, body
    return body["data"]


def call_err(client, tool, caller_id, role, args=None, code=None):
    body = call(client, tool, caller_id, role, args)
    assert body["ok"] is False, body
    assert set(body.keys()) == {"ok", "error"}
    assert set(body["error"].keys()) == {"code", "message"}
    if code is not None:
        assert body["error"]["code"] == code, body
    return body["error"]
