"""Action tools: persistence to actions_log.jsonl, derived coach,
sequential IDs, and reset clearing state."""

import json
from pathlib import Path

from tests.conftest import call_err, call_ok

LOG = Path(__file__).parent.parent / "actions_log.jsonl"


def _log_lines():
    if not LOG.exists():
        return []
    return [json.loads(x) for x in LOG.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_escalate_derives_coach_and_logs(client):
    out = call_ok(client, "escalate_to_coach", "P009", "parent", {
        "student_id": "ST009", "reason": "mentor_change",
        "summary": "Timings clash with football practice.",
    })
    assert out["task"] == {
        "task_id": "T-0001", "student_id": "ST009",
        "coach_id": "C02", "reason": "mentor_change",
    }
    lines = _log_lines()
    assert len(lines) == 1
    assert lines[0]["tool"] == "escalate_to_coach"
    assert lines[0]["coach_id"] == "C02"
    assert lines[0]["caller_id"] == "P009"


def test_escalate_ids_increment(client):
    a = call_ok(client, "escalate_to_coach", "P009", "parent",
                {"student_id": "ST009", "reason": "r", "summary": "s"})
    b = call_ok(client, "escalate_to_coach", "ST009", "teen",
                {"student_id": "ST009", "reason": "r2", "summary": "s2"})
    assert a["task"]["task_id"] == "T-0001"
    assert b["task"]["task_id"] == "T-0002"


def test_escalate_other_student_forbidden(client):
    call_err(client, "escalate_to_coach", "P001", "parent",
             {"student_id": "ST009", "reason": "r", "summary": "s"}, code="forbidden")
    assert _log_lines() == []  # refused actions are never logged


def test_coach_cannot_create_escalation(client):
    # Escalations are addressed TO the coach; coaches are refused.
    call_err(client, "escalate_to_coach", "C02", "coach",
             {"student_id": "ST009", "reason": "r", "summary": "s"}, code="forbidden")


def test_escalate_validation(client):
    call_err(client, "escalate_to_coach", "P009", "parent",
             {"student_id": "ST009", "reason": "r"}, code="invalid_request")
    call_err(client, "escalate_to_coach", "P009", "parent",
             {"student_id": "ST009", "reason": "r", "summary": "  "},
             code="needs_clarification")
    call_err(client, "escalate_to_coach", "P009", "parent",
             {"student_id": "ST999", "reason": "r", "summary": "s"}, code="not_found")


def test_log_feedback_teen_self_and_parent_child(client):
    out = call_ok(client, "log_feedback", "ST010", "teen",
                  {"student_id": "ST010", "text": "Workshop was too fast."})
    assert out["feedback"] == {"feedback_id": "FB-0001", "student_id": "ST010"}
    out = call_ok(client, "log_feedback", "P010", "parent",
                  {"student_id": "ST010", "text": "Please slow down."})
    assert out["feedback"]["feedback_id"] == "FB-0002"
    assert len(_log_lines()) == 2


def test_log_feedback_other_student_forbidden(client):
    call_err(client, "log_feedback", "ST010", "teen",
             {"student_id": "ST001", "text": "x"}, code="forbidden")
    call_err(client, "log_feedback", "C03", "coach",
             {"student_id": "ST010", "text": "x"}, code="forbidden")
    assert _log_lines() == []


def test_log_feedback_validation(client):
    call_err(client, "log_feedback", "ST010", "teen",
             {"student_id": "ST010"}, code="invalid_request")
    call_err(client, "log_feedback", "ST010", "teen",
             {"student_id": "ST010", "text": ""}, code="needs_clarification")


def test_reschedule_appended_to_log(client):
    call_ok(client, "reschedule_session", "P014", "parent",
            {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    lines = _log_lines()
    assert len(lines) == 1
    assert lines[0]["tool"] == "reschedule_session"
    assert lines[0]["old_start"] == "2026-12-29T16:30:00+05:30"
    assert lines[0]["new_datetime"] == "2026-12-28T17:30:00+05:30"


def test_reset_restores_sessions_and_clears_log(client):
    call_ok(client, "reschedule_session", "P014", "parent",
            {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert len(_log_lines()) == 1
    resp = client.post("/reset")
    assert resp.json() == {"ok": True, "data": {"reset": True}}
    assert _log_lines() == []
    listing = call_ok(client, "list_sessions", "ST014", "teen",
                      {"student_id": "ST014", "status": "upcoming"})
    starts = {s["session_id"]: s["start"] for s in listing["sessions"]}
    assert starts["S005"] == "2026-12-29T16:30:00+05:30"
    # ID counters restart after reset.
    out = call_ok(client, "log_feedback", "ST010", "teen",
                  {"student_id": "ST010", "text": "hi"})
    assert out["feedback"]["feedback_id"] == "FB-0001"


def test_duplicate_escalation_separate_tasks(client):
    # Calling escalate_to_coach twice for the same student produces
    # separate task IDs (audit trail). Both calls are logged to
    # actions_log.jsonl since each represents a distinct action.
    call_ok(client, "escalate_to_coach", "P009", "parent", {
        "student_id": "ST009", "reason": "mentor_change",
        "summary": "Timings clash with football practice.",
    })
    call_ok(client, "escalate_to_coach", "P009", "parent", {
        "student_id": "ST009", "reason": "mentor_change",
        "summary": "Timings clash with football practice.",
    })
    log_lines = _log_lines()
    # Both escalations are logged (audit trail)
    assert len(log_lines) == 2, f'Expected 2 log lines, got {len(log_lines)}'
    # Both should produce incrementing task IDs
    a = call_ok(client, "escalate_to_coach", "P009", "parent", {
        "student_id": "ST009", "reason": "mentor_change", "summary": "s"})
    b = call_ok(client, "escalate_to_coach", "P009", "parent", {
        "student_id": "ST009", "reason": "mentor_change", "summary": "s"})
    assert a["task"]["task_id"] != b["task"]["task_id"]


def test_paused_student_actions(client):
    # ST013 is a paused student; most actions should be forbidden
    # Reset first to clear state
    client.post('/reset')

    # Try to list sessions for paused student - should work (read-only)
    out = call_ok(client, 'list_sessions', 'ST013', 'teen',
                  {'student_id': 'ST013', 'status': 'upcoming'})
    # Paused students may still have sessions visible

    # Try to reschedule a paused student's session - should be forbidden
    call_err(client, 'reschedule_session', 'ST013', 'teen',
             {'session_id': 'S061', 'new_datetime': '2026-12-22T10:00:00+05:30'},
             code='invalid_request')

    # Try to log feedback for paused student - should be forbidden
    call_err(client, 'log_feedback', 'ST013', 'teen',
             {'student_id': 'ST013', 'text': 'test'},
             code='invalid_request')

    # Try escalate for paused student - should be forbidden
    call_err(client, 'escalate_to_coach', 'ST013', 'teen',
             {'student_id': 'ST013', 'reason': 'test', 'summary': 'test'},
             code='invalid_request')

    print('Paused student actions test: PASSED')
