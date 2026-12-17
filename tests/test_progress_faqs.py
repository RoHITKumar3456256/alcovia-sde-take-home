"""Progress normalization/ranges and FAQ dedup, audience, ranking."""

from tests.conftest import call_err, call_ok


# ---- progress ----------------------------------------------------------------

def test_progress_sorted_with_inclusive_range(client):
    data = call_ok(client, "get_progress", "P012", "parent",
                   {"student_id": "ST012", "from": "2026-11-01", "to": "2026-12-21"})
    assert [e["log_id"] for e in data["entries"]] == ["L045", "L046", "L047", "L048"]


def test_progress_without_range_returns_all_sorted(client):
    data = call_ok(client, "get_progress", "ST001", "teen", {"student_id": "ST001"})
    dates = [e["date"] for e in data["entries"]]
    assert dates == sorted(dates)
    assert len(data["entries"]) == 4


def test_dd_mm_yyyy_dates_normalized_and_sorted(client):
    # ST002 L006 is '17/12/2026' in source; must surface as 2026-12-17 in order.
    data = call_ok(client, "get_progress", "ST002", "teen", {"student_id": "ST002"})
    by_id = {e["log_id"]: e["date"] for e in data["entries"]}
    assert by_id["L006"] == "2026-12-17"
    assert [e["log_id"] for e in data["entries"]] == ["L008", "L007", "L005", "L006", "L057"]
    # Range filtering uses the normalized date too.
    data = call_ok(client, "get_progress", "ST002", "teen",
                   {"student_id": "ST002", "from": "2026-12-01", "to": "2026-12-31"})
    assert [e["log_id"] for e in data["entries"]] == ["L005", "L006", "L057"]


def test_lowercase_student_id_progress_merged(client):
    # L010 is stored under 'st003'; ST003 must see all 4 entries.
    data = call_ok(client, "get_progress", "ST003", "teen", {"student_id": "ST003"})
    assert [e["log_id"] for e in data["entries"]] == ["L010", "L009", "L011", "L012"]
    assert all(e["student_id"] == "ST003" for e in data["entries"])


def test_progress_allowlist_fields_only(client):
    data = call_ok(client, "get_progress", "ST001", "teen", {"student_id": "ST001"})
    for e in data["entries"]:
        assert set(e.keys()) == {"log_id", "student_id", "date", "text"}


def test_new_student_progress_empty_not_error(client):
    # ST015 joined Dec 14 and has no progress yet: empty list, ok:true.
    data = call_ok(client, "get_progress", "P015", "parent", {"student_id": "ST015"})
    assert data["entries"] == []


def test_pending_text_returned_verbatim(client):
    data = call_ok(client, "get_progress", "ST002", "teen", {"student_id": "ST002"})
    texts = [e["text"] for e in data["entries"]]
    assert "'Build the first prototype' is still pending; not submitted yet." in texts


def test_progress_bad_range_invalid(client):
    call_err(client, "get_progress", "ST001", "teen",
             {"student_id": "ST001", "from": "2026-12-31", "to": "2026-01-01"},
             code="invalid_request")
    call_err(client, "get_progress", "ST001", "teen",
             {"student_id": "ST001", "from": "not-a-date"}, code="invalid_request")


# ---- roadmaps ------------------------------------------------------------------

def test_missing_roadmap_not_found(client):
    # ST015 exists and P015 is authorized, but no roadmap is on file.
    call_err(client, "get_roadmap", "P015", "parent",
             {"student_id": "ST015"}, code="not_found")


def test_roadmap_shape_matches_sample(client):
    data = call_ok(client, "get_roadmap", "ST001", "teen", {"student_id": "ST001"})
    assert set(data.keys()) == {"student_id", "updated_at", "goals"}
    assert data["goals"][0]["goal_id"] == "ST001-G1"
    assert data["goals"][0]["milestones"][0] == {
        "milestone_id": "ST001-G1-M1",
        "title": "Shortlist three career paths",
        "status": "done",
        "due_date": "2026-10-24",
    }


# ---- FAQs -----------------------------------------------------------------------

def _faq_ids(data):
    return [r["faq_id"] for r in data["results"]]


def test_faq_latest_duplicate_wins_reschedule(client):
    data = call_ok(client, "search_faqs", "ST004", "teen",
                   {"query": "how do I reschedule a session"})
    assert data["results"][0]["faq_id"] == "F017"
    assert "12 hours" in data["results"][0]["answer"]
    assert "F002" not in _faq_ids(data)


def test_faq_latest_duplicate_wins_refund(client):
    data = call_ok(client, "search_faqs", "P001", "parent",
                   {"query": "what is the refund policy"})
    assert data["results"][0]["faq_id"] == "F018"
    assert "F003" not in _faq_ids(data)


def test_internal_faqs_hidden_from_families_coach_sees(client):
    for caller_id, role in (("ST001", "teen"), ("P001", "parent")):
        data = call_ok(client, "search_faqs", caller_id, role,
                       {"query": "retention discount coach offer"})
        assert "F020" not in _faq_ids(data)
        data = call_ok(client, "search_faqs", caller_id, role,
                       {"query": "escalation SLA"})
        assert "F021" not in _faq_ids(data)
    data = call_ok(client, "search_faqs", "C01", "coach",
                   {"query": "retention discount coach offer"})
    assert data["results"][0]["faq_id"] == "F020"


def test_faq_no_match_empty_not_guessed(client):
    data = call_ok(client, "search_faqs", "ST001", "teen",
                   {"query": "quantum teleportation homework"})
    assert data["results"] == []


def test_faq_empty_query_clarification(client):
    call_err(client, "search_faqs", "ST001", "teen", {"query": "   "},
             code="needs_clarification")
    call_err(client, "search_faqs", "ST001", "teen", {}, code="invalid_request")


def test_faq_allowlist_fields_only(client):
    data = call_ok(client, "search_faqs", "ST004", "teen",
                   {"query": "how long is a mentor session"})
    assert data["results"][0]["faq_id"] == "F004"
    for r in data["results"]:
        assert set(r.keys()) == {"faq_id", "question", "answer", "updated_at"}
