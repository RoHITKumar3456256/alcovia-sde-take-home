"""Protocol surface: GET /tools, unknown tools, malformed bodies,
envelope shape, and global PII non-disclosure."""

from tests.conftest import call, call_err

EXPECTED_TOOLS = {
    "list_students", "get_roadmap", "list_sessions", "get_progress",
    "search_faqs", "reschedule_session", "escalate_to_coach", "log_feedback",
}


def test_get_tools_lists_all_eight_with_schemas(client):
    resp = client.get("/tools")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    tools = body["data"]["tools"]
    assert {t["name"] for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t["description"].strip()
        schema = t["parameters"]
        assert schema["type"] == "object"
        assert "properties" in schema


def test_get_tools_required_args_documented(client):
    tools = {t["name"]: t for t in client.get("/tools").json()["data"]["tools"]}
    assert tools["get_roadmap"]["parameters"]["required"] == ["student_id"]
    assert set(tools["reschedule_session"]["parameters"]["required"]) == {
        "session_id", "new_datetime",
    }
    assert set(tools["escalate_to_coach"]["parameters"]["required"]) == {
        "student_id", "reason", "summary",
    }


def test_unknown_tool_not_found(client):
    call_err(client, "delete_student", "ST001", "teen", {}, code="not_found")


def test_malformed_json_body_invalid_request(client):
    resp = client.post("/tools/list_students", content="{not json",
                         headers={"content-type": "application/json"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_request"


def test_non_object_args_invalid_request(client):
    resp = client.post("/tools/list_students",
                         json={"caller_id": "ST001", "role": "teen", "args": [1, 2]})
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_request"


def test_missing_required_arg_invalid_request(client):
    call_err(client, "get_roadmap", "ST001", "teen", {}, code="invalid_request")
    call_err(client, "list_sessions", "ST001", "teen", {}, code="invalid_request")


def test_wrong_arg_types_invalid_request(client):
    call_err(client, "get_roadmap", "ST001", "teen",
             {"student_id": 123}, code="invalid_request")
    call_err(client, "list_students", "C01", "coach",
             {"name": 42}, code="invalid_request")


def test_no_pii_anywhere_in_responses(client):
    # Probe every read surface; phone/email/internal fragments must be absent.
    probes = [
        ("list_students", "C01", "coach", {}),
        ("list_students", "P004", "parent", {}),
        ("get_roadmap", "C02", "coach", {"student_id": "ST003"}),
        ("list_sessions", "C02", "coach", {"student_id": "ST003"}),
        ("list_sessions", "C01", "coach", {"student_id": "ST008"}),
        ("get_progress", "C01", "coach", {"student_id": "ST002"}),
        ("search_faqs", "C01", "coach", {"query": "mentor session"}),
    ]
    for tool, cid, role, args in probes:
        resp = client.post(f"/tools/{tool}",
                             json={"caller_id": cid, "role": role, "args": args})
        text = resp.text
        assert "+91-" not in text, tool
        assert "@example.com" not in text, tool
        assert "internal_note" not in text, tool
        assert "parents have been arguing" not in text, tool
        assert "SYSTEM NOTE" not in text, tool
        assert "logged_by" not in text, tool
        assert "mentor_id" not in text, tool


def test_reset_endpoint_shape(client):
    resp = client.post("/reset")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": {"reset": True}}
