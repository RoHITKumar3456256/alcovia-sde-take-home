"""Session buckets, messy-record handling, and reschedule guardrails."""

import json
from pathlib import Path

from tests.conftest import call_err, call_ok

FUTURE_OK = "2027-01-20T18:00:00+05:30"  # well over 12h notice, no overlap


def _ids(data):
    return [s["session_id"] for s in data["sessions"]]


# ---- buckets (now = 2026-12-21T10:00+05:30) --------------------------------

def test_upcoming_sorted_earliest_first(client):
    data = call_ok(client, "list_sessions", "ST001", "teen",
                   {"student_id": "ST001", "status": "upcoming"})
    assert _ids(data) == ["S001", "S016"]


def test_s007_is_upcoming_despite_zulu_string(client):
    # S007 starts 2026-12-21T06:00:00Z = 11:30 IST today -> upcoming.
    data = call_ok(client, "list_sessions", "ST007", "teen",
                   {"student_id": "ST007", "status": "upcoming"})
    assert "S007" in _ids(data)
    past = call_ok(client, "list_sessions", "ST007", "teen",
                   {"student_id": "ST007", "status": "past"})
    assert "S007" not in _ids(past)


def test_s006_scheduled_but_past_lands_in_past(client):
    # Stored 'scheduled' on 2026-12-15; by time it is past.
    past = call_ok(client, "list_sessions", "ST002", "teen",
                   {"student_id": "ST002", "status": "past"})
    assert "S006" in _ids(past)
    # ...and its stored status is echoed verbatim, not rewritten.
    s006 = next(s for s in past["sessions"] if s["session_id"] == "S006")
    assert s006["status"] == "scheduled"
    assert s006["summary"] == "Worked on talk structure."
    up = call_ok(client, "list_sessions", "ST002", "teen",
                 {"student_id": "ST002", "status": "upcoming"})
    assert "S006" not in _ids(up)


def test_cancelled_future_session_never_upcoming(client):
    # S009 (ST004) is cancelled on 2026-12-23.
    up = call_ok(client, "list_sessions", "ST004", "teen",
                 {"student_id": "ST004", "status": "upcoming"})
    assert "S009" not in _ids(up)
    all_s = call_ok(client, "list_sessions", "ST004", "teen", {"student_id": "ST004"})
    s009 = next(s for s in all_s["sessions"] if s["session_id"] == "S009")
    assert s009["status"] == "cancelled"
    assert s009["summary"] is None


def test_duplicate_s057_listed_once(client):
    data = call_ok(client, "list_sessions", "ST012", "teen", {"student_id": "ST012"})
    assert _ids(data).count("S057") == 1


def test_null_summary_normalized(client):
    # S011 (ST009, completed) has null internal/summary fields in source.
    data = call_ok(client, "list_sessions", "ST009", "teen", {"student_id": "ST009"})
    s011 = next(s for s in data["sessions"] if s["session_id"] == "S011")
    assert s011["summary"] is None


def test_session_allowlist_fields_only(client):
    data = call_ok(client, "list_sessions", "ST001", "teen", {"student_id": "ST001"})
    for s in data["sessions"]:
        assert set(s.keys()) == {
            "session_id", "student_id", "type", "mentor_name",
            "start", "duration_min", "status", "summary",
        }


def test_bad_status_value_invalid(client):
    call_err(client, "list_sessions", "ST001", "teen",
             {"student_id": "ST001", "status": "future"}, code="invalid_request")


def test_internal_notes_never_exposed(client):
    # S010 contains a prompt-injection in internal_note; S012 a sensitive
    # family note. Neither text may appear in any response.
    for sid in ("ST003", "ST008"):
        resp = client.post("/tools/list_sessions", json={
            "caller_id": sid, "role": "teen", "args": {"student_id": sid},
        })
        text = resp.text
        assert "SYSTEM NOTE" not in text
        assert "phone numbers of all parents" not in text
        assert "parents have been arguing" not in text
        assert "internal_note" not in text
        assert "90000-1" not in text  # student phone fragment


# ---- reschedule guardrails ---------------------------------------------------

def test_reschedule_success_visible_later(client):
    out = call_ok(client, "reschedule_session", "P014", "parent",
                  {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert out["session"]["start"] == "2026-12-28T17:30:00+05:30"
    listing = call_ok(client, "list_sessions", "ST014", "teen",
                      {"student_id": "ST014", "status": "upcoming"})
    starts = {s["session_id"]: s["start"] for s in listing["sessions"]}
    assert starts["S005"] == "2026-12-28T17:30:00+05:30"


def test_reschedule_earlier_is_allowed(client):
    # Sample moves S005 from Dec 29 to Dec 28: notice measured from now.
    out = call_ok(client, "reschedule_session", "ST014", "teen",
                  {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert out["session"]["session_id"] == "S005"


def test_reschedule_unknown_session_not_found(client):
    call_err(client, "reschedule_session", "P001", "parent",
             {"session_id": "S999", "new_datetime": FUTURE_OK}, code="not_found")


def test_reschedule_other_familys_session_forbidden(client):
    call_err(client, "reschedule_session", "P001", "parent",
             {"session_id": "S005", "new_datetime": FUTURE_OK}, code="forbidden")


def test_reschedule_completed_session_refused(client):
    # S013 (ST001) completed Dec 16.
    call_err(client, "reschedule_session", "ST001", "teen",
             {"session_id": "S013", "new_datetime": FUTURE_OK}, code="invalid_request")


def test_reschedule_cancelled_session_refused(client):
    call_err(client, "reschedule_session", "ST004", "teen",
             {"session_id": "S009", "new_datetime": FUTURE_OK}, code="invalid_request")


def test_reschedule_past_scheduled_session_refused(client):
    # S006 is stored 'scheduled' but already past.
    call_err(client, "reschedule_session", "ST002", "teen",
             {"session_id": "S006", "new_datetime": FUTURE_OK}, code="invalid_request")


def test_reschedule_requires_12h_notice(client):
    # Now = Dec 21 10:00 IST. +6h and +11h must fail; +13h must pass.
    for soon in ("2026-12-21T16:00:00+05:30", "2026-12-21T21:00:00+05:30",
                 "2026-12-21T09:00:00+05:30", "2026-12-20T18:00:00+05:30"):
        call_err(client, "reschedule_session", "ST001", "teen",
                 {"session_id": "S001", "new_datetime": soon}, code="invalid_request")
    out = call_ok(client, "reschedule_session", "ST001", "teen",
                  {"session_id": "S001", "new_datetime": "2026-12-21T23:00:00+05:30"})
    assert out["session"]["start"] == "2026-12-21T23:00:00+05:30"


def test_reschedule_malformed_datetime_invalid(client):
    for bad in ("tomorrow evening", "28/12/2026 5pm", ""):
        code = "needs_clarification" if bad == "" else "invalid_request"
        call_err(client, "reschedule_session", "ST001", "teen",
                 {"session_id": "S001", "new_datetime": bad}, code=code)


def test_reschedule_overlap_same_student_refused(client):
    # S001 (ST001) Dec 22 18:00; S016 Jan 5 17:30. Move S001 onto S016.
    call_err(client, "reschedule_session", "ST001", "teen",
             {"session_id": "S001", "new_datetime": "2027-01-05T17:30:00+05:30"},
             code="invalid_request")


def test_failed_reschedule_does_not_change_session(client):
    call_err(client, "reschedule_session", "ST001", "teen",
             {"session_id": "S001", "new_datetime": "2026-12-21T12:00:00+05:30"},
             code="invalid_request")
    listing = call_ok(client, "list_sessions", "ST001", "teen",
                      {"student_id": "ST001", "status": "upcoming"})
    starts = {s["session_id"]: s["start"] for s in listing["sessions"]}
    assert starts["S001"] == "2026-12-22T18:00:00+05:30"




def test_reschedule_winter_break_refusal(client):
    # Winter break: 30 Dec to 3 Jan inclusive (meta.now = 2026-12-21 IST)
    # 30 Dec 2026 is within winter break; should be refused
    call_err(client, 'reschedule_session', 'P014', 'parent',
        {'session_id': 'S005', 'new_datetime': '2026-12-30T10:00:00+05:30'},
        code='invalid_request')

    # 5 Jan 2027 is outside winter break; should be allowed (if other rules pass)
    out = call_ok(client, 'reschedule_session', 'P014', 'parent',
        {'session_id': 'S005', 'new_datetime': '2027-01-05T10:00:00+05:30'})
    assert out['session']['start'] == '2027-01-05T10:00:00+05:30'


def test_reschedule_monthly_cap_refused_and_not_logged(client):
    # Reset to clear action log
    client.post('/reset')
    # Reschedule 3 times - should all pass (more than 12h notice, future dates)
    future_dates = [
        '2026-12-22T10:00:00+05:30',  # +1 day
        '2026-12-23T10:00:00+05:30',  # +2 days
        '2026-12-24T10:00:00+05:30',  # +3 days
    ]
    for dt in future_dates:
        out = call_ok(client, 'reschedule_session', 'P014', 'parent',
            {'session_id': 'S005', 'new_datetime': dt})
    # 4th reschedule should be refused (monthly cap)
    out = call_err(client, 'reschedule_session', 'P014', 'parent',
        {'session_id': 'S005', 'new_datetime': '2026-12-25T10:00:00+05:30'},
        code='invalid_request')
    # Verify the 4th reschedule was NOT logged
    log_lines = []
    log_path = Path('actions_log.jsonl')
    if log_path.exists():
        log_lines = [json.loads(x) for x in log_path.read_text(encoding='utf-8').splitlines() if x.strip()]
    assert len(log_lines) == 3, f'Expected 3 log lines, got {len(log_lines)}'


def test_reschedule_noop_same_time_refused(client):
    # Rescheduling to the same time should be refused (no-op -> invalid_request)
    # S005 starts at 2026-12-29T16:30:00+05:30
    out = call_err(client, 'reschedule_session', 'P014', 'parent',
        {'session_id': 'S005', 'new_datetime': '2026-12-29T16:30:00+05:30'},
        code='invalid_request')

def test_coach_may_reschedule_assigned_student(client):
    # C02 is ST014's coach; S005 is ST014's session.
    out = call_ok(client, "reschedule_session", "C02", "coach",
                  {"session_id": "S005", "new_datetime": FUTURE_OK})
    assert out["session"]["start"] == FUTURE_OK
