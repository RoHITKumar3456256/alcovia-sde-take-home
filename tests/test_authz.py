"""Centralized authorization: teen=self, parent=linked children,
coach=assigned students. Cross-family probes must be forbidden and
must not leak the other family's data."""

import pytest

from tests.conftest import call_err, call_ok


# ---- list_students scoping -------------------------------------------------

def test_teen_sees_only_self(client):
    data = call_ok(client, "list_students", "ST001", "teen")
    assert [s["student_id"] for s in data["students"]] == ["ST001"]


def test_parent_sees_only_linked_children(client):
    data = call_ok(client, "list_students", "P001", "parent")
    assert [s["student_id"] for s in data["students"]] == ["ST001"]


def test_parent_with_two_children(client):
    data = call_ok(client, "list_students", "P004", "parent")
    assert [s["student_id"] for s in data["students"]] == ["ST005", "ST006"]


def test_two_parents_share_one_student(client):
    for pid in ("P006", "P007"):
        data = call_ok(client, "list_students", pid, "parent")
        assert [s["student_id"] for s in data["students"]] == ["ST008"]


def test_coach_sees_assigned_students_only(client):
    data = call_ok(client, "list_students", "C01", "coach")
    assert [s["student_id"] for s in data["students"]] == [
        "ST001", "ST002", "ST005", "ST008", "ST012",
    ]


def test_name_filter_stays_inside_authorized_scope(client):
    # Two Aaravs exist (ST003 Aarav Mehta, ST011 aarav khanna).
    # P003 is only ST003's parent: must never learn ST011 exists.
    data = call_ok(client, "list_students", "P003", "parent", {"name": "aarav"})
    assert [s["student_id"] for s in data["students"]] == ["ST003"]
    # Coach C02 has both assigned: both match, case-insensitively.
    data = call_ok(client, "list_students", "C02", "coach", {"name": "AARAV"})
    assert [s["student_id"] for s in data["students"]] == ["ST003", "ST011"]
    # Teen ST003 filtering by the other Aarav's name sees nothing.
    data = call_ok(client, "list_students", "ST003", "teen", {"name": "khanna"})
    assert data["students"] == []


def test_student_allowlist_fields_only(client):
    data = call_ok(client, "list_students", "P001", "parent")
    assert set(data["students"][0].keys()) == {
        "student_id", "name", "grade", "coach_id", "status",
    }


# ---- direct student access --------------------------------------------------

@pytest.mark.parametrize("tool,args", [
    ("get_roadmap", {"student_id": "ST002"}),
    ("list_sessions", {"student_id": "ST002"}),
    ("get_progress", {"student_id": "ST002"}),
])
def test_teen_cannot_access_other_student(client, tool, args):
    call_err(client, tool, "ST001", "teen", args, code="forbidden")


@pytest.mark.parametrize("tool,args", [
    ("get_roadmap", {"student_id": "ST002"}),
    ("list_sessions", {"student_id": "ST002"}),
    ("get_progress", {"student_id": "ST002"}),
])
def test_parent_cannot_access_unlinked_student(client, tool, args):
    call_err(client, tool, "P001", "parent", args, code="forbidden")


def test_coach_cannot_access_unassigned_student(client):
    call_err(client, "get_roadmap", "C01", "coach", {"student_id": "ST003"}, code="forbidden")


def test_unknown_student_is_not_found(client):
    call_err(client, "get_roadmap", "ST001", "teen", {"student_id": "ST999"}, code="not_found")
    call_err(client, "list_sessions", "P001", "parent", {"student_id": "ST999"}, code="not_found")


def test_student_id_case_insensitive(client):
    data = call_ok(client, "get_roadmap", "ST001", "teen", {"student_id": "st001"})
    assert data["student_id"] == "ST001"


# ---- caller identity --------------------------------------------------------

@pytest.mark.parametrize("caller_id,role", [
    ("ST001", "parent"),   # teen ID presented as parent
    ("P001", "teen"),      # parent ID presented as teen
    ("C01", "parent"),     # coach ID presented as parent
    ("P999", "parent"),    # unknown parent
    ("ST999", "teen"),     # unknown teen
    ("C99", "coach"),      # unknown coach
    ("M01", "coach"),      # mentors have no valid role namespace
])
def test_mismatched_or_unknown_caller_forbidden(client, caller_id, role):
    call_err(client, "list_students", caller_id, role, {}, code="forbidden")


@pytest.mark.parametrize("caller_id,role", [
    (None, "teen"),
    ("ST001", None),
    ("", "teen"),
    ("ST001", "admin"),
    ("ST001", ""),
])
def test_missing_or_bad_identity_fields_invalid(client, caller_id, role):
    body = client.post(
        "/tools/list_students",
        json={"caller_id": caller_id, "role": role, "args": {}},
    ).json()
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_request"


def test_unknown_caller_cannot_search_faqs(client):
    call_err(client, "search_faqs", "P999", "parent", {"query": "refund"}, code="forbidden")
