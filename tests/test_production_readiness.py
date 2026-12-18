"""Production readiness tests: read-only FS safety, IST monthly cap, and RBAC."""

from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_write_endpoints_survive_readonly_filesystem():
    """Simulate Vercel's read-only filesystem on LOG_PATH.open and verify no HTTP 500."""
    with patch("pathlib.Path.open", side_effect=OSError(30, "Read-only file system")):
        r1 = client.post(
            "/tools/escalate_to_coach",
            json={
                "caller_id": "ST001",
                "role": "teen",
                "args": {
                    "student_id": "ST001",
                    "reason": "Need help",
                    "summary": "Testing read-only FS",
                },
            },
        )
        assert r1.status_code == 200, r1.text
        assert r1.json()["ok"] is True, r1.json()

        r2 = client.post(
            "/tools/log_feedback",
            json={
                "caller_id": "P001",
                "role": "parent",
                "args": {
                    "student_id": "ST001",
                    "text": "Great session",
                },
            },
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["ok"] is True, r2.json()

        r3 = client.post(
            "/tools/reschedule_session",
            json={
                "caller_id": "ST001",
                "role": "teen",
                "args": {
                    "session_id": "S001",
                    "new_datetime": "2026-12-28T17:30:00+05:30",
                },
            },
        )
        assert r3.status_code == 200, r3.text
        assert r3.json()["ok"] is True, r3.json()


def test_rbac_all_roles_matrix():
    """Verify Teen, Parent, Coach, and Admin RBAC boundaries."""
    # Teen can read own student, forbidden on another student
    r_own = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}},
    )
    assert r_own.status_code == 200 and r_own.json()["ok"] is True

    r_other = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST002"}},
    )
    assert r_other.status_code == 200
    assert r_other.json()["ok"] is False
    assert r_other.json()["error"]["code"] == "forbidden"

    # Parent can read linked student
    r_parent = client.post(
        "/tools/get_progress",
        json={"caller_id": "P001", "role": "parent", "args": {"student_id": "ST001"}},
    )
    assert r_parent.status_code == 200 and r_parent.json()["ok"] is True

    # Coach cannot call family-only write endpoints
    r_coach = client.post(
        "/tools/escalate_to_coach",
        json={
            "caller_id": "C001",
            "role": "coach",
            "args": {
                "student_id": "ST001",
                "reason": "x",
                "summary": "y",
            },
        },
    )
    assert r_coach.status_code == 200
    assert r_coach.json()["ok"] is False
    assert r_coach.json()["error"]["code"] == "forbidden"

    # Admin cannot call family-only log_feedback

    r_admin_fb = client.post(
        "/tools/log_feedback",
        json={
            "caller_id": "ADM001",
            "role": "admin",
            "args": {
                "student_id": "ST001",
                "text": "admin note",
            },
        },
    )
    assert r_admin_fb.status_code == 200
    assert r_admin_fb.json()["ok"] is False
    assert r_admin_fb.json()["error"]["code"] in ("forbidden", "invalid_request")
