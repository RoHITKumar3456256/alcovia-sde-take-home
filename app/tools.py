"""The eight tool handlers plus GET /tools definitions.

Serializers are strict allowlists matching sample_calls.json exactly:
fields not in the sample responses (internal_note, phone, email,
mentor_id, logged_by, category, audience, joined_on, parent_ids)
are never emitted, for any role.
"""

import re
from datetime import datetime, timedelta

from .authz import can_access, require_family_action, require_student_access
from .errors import forbidden, invalid_request, needs_clarification, not_found
import json
from .store import parse_datetime, _IST

MIN_NOTICE = timedelta(hours=12)  # latest FAQ F017 (2026-09-01) policy

# ---------------------------------------------------------------- helpers

def _req_str(args: dict, key: str) -> str:
    if key not in args or args[key] is None:
        raise invalid_request(f"missing required argument: {key}")
    value = args[key]
    if not isinstance(value, str):
        raise invalid_request(f"argument {key} must be a string")
    if not value.strip():
        raise needs_clarification(f"argument {key} must not be empty; please provide it")
    return value.strip()


def _opt_str(args: dict, key: str):
    if key not in args or args[key] is None:
        return None
    if not isinstance(args[key], str):
        raise invalid_request(f"argument {key} must be a string")
    return args[key].strip()


def _student_or_404(store, student_id: str) -> dict:
    student = store.get_student(student_id)
    if student is None:
        raise not_found(f"student not found: {student_id.upper()}")
    return student


def _parse_date_arg(value: str, key: str):
    from .store import _parse_progress_date

    try:
        return _parse_progress_date(value)
    except (ValueError, TypeError):
        raise invalid_request(
            f"argument {key} must be a date (YYYY-MM-DD or DD/MM/YYYY), got: {value!r}"
        )


def public_student(s: dict) -> dict:
    return {
        "student_id": s["student_id"],
        "name": s["name"],
        "grade": s["grade"],
        "coach_id": s["coach_id"],
        "status": s["status"],
    }


def public_session(s: dict) -> dict:
    return {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"],
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s["summary"],
    }


def _action(store, caller, tool, **fields):
    record = {
        "tool": tool,
        "caller_id": caller.caller_id,
        "role": caller.role,
        "at": store.now.isoformat(),
    }
    record.update(fields)
    store.append_action(record)


# ------------------------------------------------------------------- tools

def list_students(store, caller, args):
    from .authz import allowed_student_ids

    name = _opt_str(args, "name")
    allowed = allowed_student_ids(store, caller)
    rows = [store.students[sid] for sid in sorted(allowed) if sid in store.students]
    if name:
        needle = name.lower()
        rows = [r for r in rows if needle in r["name"].lower()]
    return {"students": [public_student(r) for r in rows]}


def get_roadmap(store, caller, args):
    student_id = _req_str(args, "student_id")
    _student_or_404(store, student_id)
    require_student_access(store, caller, student_id)
    roadmap = store.roadmaps.get(student_id.upper())
    if roadmap is None:
        raise not_found(f"no roadmap on file for student {student_id.upper()}")
    return {
        "student_id": roadmap["student_id"].upper(),
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def list_sessions(store, caller, args):
    student_id = _req_str(args, "student_id")
    status = _opt_str(args, "status")
    if status is not None and status not in ("upcoming", "past"):
        raise invalid_request("status must be 'upcoming', 'past', or omitted")
    _student_or_404(store, student_id)
    require_student_access(store, caller, student_id)

    rows = store.sessions_for_student(student_id)
    if status == "upcoming":
        rows = [
            s for s in rows
            if s["status"] == "scheduled" and s["start_dt"] >= store.now
        ]
    elif status == "past":
        rows = [s for s in rows if s["start_dt"] < store.now]
    rows = sorted(rows, key=lambda s: (s["start_dt"], s["session_id"]))
    return {"sessions": [public_session(s) for s in rows]}


def get_progress(store, caller, args):
    student_id = _req_str(args, "student_id")
    date_from = _opt_str(args, "from")
    date_to = _opt_str(args, "to")
    frm = _parse_date_arg(date_from, "from") if date_from else None
    to = _parse_date_arg(date_to, "to") if date_to else None
    if frm is not None and to is not None and frm > to:
        raise invalid_request("argument 'from' must not be after 'to'")
    _student_or_404(store, student_id)
    require_student_access(store, caller, student_id)

    rows = store.progress_for_student(student_id)
    if frm is not None:
        rows = [r for r in rows if r["date_obj"] >= frm]
    if to is not None:
        rows = [r for r in rows if r["date_obj"] <= to]
    return {
        "entries": [
            {
                "log_id": r["log_id"],
                "student_id": r["student_id"],
                "date": r["date"],
                "text": r["text"],
            }
            for r in rows
        ]
    }


_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "how", "what", "when",
    "where", "who", "why", "do", "does", "did", "i", "you", "my", "me",
    "can", "will", "it", "in", "on", "at", "to", "for", "of", "and", "or",
}


def _tokens(text: str):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


def search_faqs(store, caller, args):
    query = _req_str(args, "query")
    qtokens = _tokens(query)
    if not qtokens:
        return {"results": []}

    # Audience filter first (internal FAQs are coach-only, absent otherwise),
    # then de-duplicate by question keeping the latest updated_at.
    visible = [
        f for f in store.faqs
        if caller.role == "coach" or f.get("audience") == "all"
    ]
    latest = {}
    for faq in visible:
        key = re.sub(r"\s+", " ", faq["question"].strip().lower())
        if key not in latest or faq["updated_at"] > latest[key]["updated_at"]:
            latest[key] = faq

    scored = []
    for faq in latest.values():
        q_tokens = set(_tokens(faq["question"]))
        a_tokens = set(_tokens(faq["answer"]))
        score = 3 * sum(1 for t in qtokens if t in q_tokens)
        score += sum(1 for t in qtokens if t in a_tokens)
        if query.lower() in faq["question"].lower():
            score += 10
        if score > 0:
            scored.append((score, faq["updated_at"], faq["faq_id"], faq))
    # Best score first; ties broken by most recently updated, then faq_id.
    scored.sort(key=lambda x: (x[1], x[2]), reverse=True)
    scored.sort(key=lambda x: -x[0])
    return {
        "results": [
            {
                "faq_id": f["faq_id"],
                "question": f["question"],
                "answer": f["answer"],
                "updated_at": f["updated_at"],
            }
            for _, _, _, f in scored
        ]
    }


def reschedule_session(store, caller, args):
    session_id = _req_str(args, "session_id")
    new_raw = _req_str(args, "new_datetime")
    try:
        new_dt = parse_datetime(new_raw)
    except (ValueError, TypeError):
        raise invalid_request(
            "new_datetime must be an ISO 8601 datetime with timezone, "
            f"e.g. 2026-12-28T17:30:00+05:30; got: {new_raw!r}"
        )
    session = store.get_session(session_id)
    if session is None:
        raise not_found(f"session not found: {session_id.upper()}")
    if not can_access(store, caller, session["student_id"]):
        raise forbidden(
            f"{caller.role} {caller.caller_id} is not authorized for this session"
        )
    if session["status"] != "scheduled" or session["start_dt"] < store.now:
        raise invalid_request(
            "only future scheduled sessions can be rescheduled "
            f"(session {session['session_id']} is {session['status']} at {session['start']})"
        )
    # Winter break refusal (FAQ F016: no sessions from 30 Dec to 3 Jan)
    wb_start = datetime(store.now.year, 12, 30, 0, 0, 0, tzinfo=_IST)
    wb_end = datetime(store.now.year + 1, 1, 3, 23, 59, 59, tzinfo=_IST)
    if wb_start <= new_dt <= wb_end:
        raise invalid_request(
            "rescheduling is not allowed during winter break (30 Dec to 3 Jan)"
        )
    # Monthly cap: refuse if student already has 3 reschedules in the same calendar month
    # Count from actions_log.jsonl
    calendar_month = new_dt.month
    calendar_year = new_dt.year
    reschedule_count = 0
    try:
        with open("actions_log.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    record = json.loads(line)
                    if record.get("tool") == "reschedule_session":
                        action_dt_str = record.get("at", "")
                        action_dt = parse_datetime(action_dt_str)
                        if action_dt.year == calendar_year and action_dt.month == calendar_month:
                            reschedule_count += 1
                except (json.JSONDecodeError, ValueError):
                    continue
    except FileNotFoundError:
        pass
    if reschedule_count >= 3:
        raise invalid_request(
            "student has already rescheduled 3 times this month; the 4th reschedule is refused"
        )
    # No-op check: rescheduling to the same time is refused
    if new_dt == session["start_dt"]:
        raise invalid_request(
            "rescheduling to the same time is not allowed (no-op); provide a new time"
        )
    # Keep existing rules
    if new_dt < store.now + MIN_NOTICE:
        raise invalid_request(
            "sessions must be rescheduled with at least 12 hours' notice "
            "(current policy); new_datetime is too soon"
        )
    new_end = new_dt + timedelta(minutes=session["duration_min"])
    for other in store.sessions_for_student(session["student_id"]):
        if other["session_id"] == session["session_id"]:
            continue
        if other["status"] == "cancelled":
            continue
        o_start = other["start_dt"]
        o_end = o_start + timedelta(minutes=other["duration_min"])
        if new_dt < o_end and new_end > o_start:
            raise invalid_request(
                f"new time overlaps existing session {other['session_id']} "
                f"at {other['start']}"
            )
    with store.lock:
        old_start = session["start"]
        store.reschedule(session, new_raw, new_dt)
        _action(
            store, caller, "reschedule_session",
            session_id=session["session_id"],
            student_id=session["student_id"],
            old_start=old_start,
            new_datetime=new_raw,
        )
    return {"session": public_session(session)}


def escalate_to_coach(store, caller, args):
    student_id = _req_str(args, "student_id")
    reason = _req_str(args, "reason")
    summary = _req_str(args, "summary")
    student = _student_or_404(store, student_id)
    if student["status"] == "paused":
        raise invalid_request("cannot act on a paused student")
    require_family_action(caller)
    require_student_access(store, caller, student_id)
    with store.lock:
        task_id = store.next_task_id()
        _action(
            store, caller, "escalate_to_coach",
            task_id=task_id,
            student_id=student["student_id"],
            coach_id=student["coach_id"],
            reason=reason,
            summary=summary,
        )
    return {
        "task": {
            "task_id": task_id,
            "student_id": student["student_id"],
            "coach_id": student["coach_id"],
            "reason": reason,
        }
    }


def log_feedback(store, caller, args):
    student_id = _req_str(args, "student_id")
    text = _req_str(args, "text")
    student = _student_or_404(store, student_id)
    if student["status"] == "paused":
        raise invalid_request("cannot act on a paused student")
    require_family_action(caller)
    require_student_access(store, caller, student_id)
    with store.lock:
        feedback_id = store.next_feedback_id()
        _action(
            store, caller, "log_feedback",
            feedback_id=feedback_id,
            student_id=student["student_id"],
            text=text,
        )
    return {
        "feedback": {
            "feedback_id": feedback_id,
            "student_id": student["student_id"],
        }
    }


HANDLERS = {
    "list_students": list_students,
    "get_roadmap": get_roadmap,
    "list_sessions": list_sessions,
    "get_progress": get_progress,
    "search_faqs": search_faqs,
    "reschedule_session": reschedule_session,
    "escalate_to_coach": escalate_to_coach,
    "log_feedback": log_feedback,
}

# ------------------------------------------------------------ GET /tools

def _schema(properties, required):
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TOOL_DEFS = [
    {
        "name": "list_students",
        "description": (
            "List the students the caller is allowed to act for. Call this first "
            "when you do not know the caller's student(s), or to resolve a name "
            "to a student_id. Teen callers only ever see themself; parents only "
            "their linked children; coaches only their assigned students. "
            "Optional name filter is a case-insensitive substring match applied "
            "within that authorized set only. Returns student_id, name, grade, "
            "coach_id and status for each match (possibly an empty list)."
        ),
        "parameters": _schema(
            {
                "name": {
                    "type": "string",
                    "description": "Optional case-insensitive name substring, e.g. 'aarav'.",
                }
            },
            [],
        ),
    },
    {
        "name": "get_roadmap",
        "description": (
            "Get one student's roadmap: goals and their milestones with status "
            "and due dates. Requires student_id (use list_students to resolve "
            "names). Only call for a student the caller is authorized for "
            "(themself, their child, or their coached student); otherwise the "
            "tool returns forbidden. If the student has no roadmap on file yet "
            "(e.g. just joined), returns not_found — do not invent goals."
        ),
        "parameters": _schema(
            {"student_id": {"type": "string", "description": "Student ID, e.g. ST001."}},
            ["student_id"],
        ),
    },
    {
        "name": "list_sessions",
        "description": (
            "List a student's mentor sessions sorted by start time (earliest "
            "first). Optional status filters to 'upcoming' (scheduled sessions "
            "at or after now) or 'past' (sessions before now); omit it for all. "
            "Each session includes its family-safe summary (null for upcoming "
            "sessions). Requires student_id for a student the caller is "
            "authorized for; otherwise forbidden."
        ),
        "parameters": _schema(
            {
                "student_id": {"type": "string", "description": "Student ID, e.g. ST001."},
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional: 'upcoming', 'past', or omit for all sessions.",
                },
            },
            ["student_id"],
        ),
    },
    {
        "name": "get_progress",
        "description": (
            "Get dated progress log entries for a student, earliest first. "
            "Optional from/to dates (YYYY-MM-DD) filter inclusively. Requires "
            "student_id for a student the caller is authorized for; otherwise "
            "forbidden. An empty entries list means no progress was logged in "
            "that range — do not infer progress that is not listed."
        ),
        "parameters": _schema(
            {
                "student_id": {"type": "string", "description": "Student ID, e.g. ST012."},
                "from": {"type": "string", "description": "Optional start date YYYY-MM-DD (inclusive)."},
                "to": {"type": "string", "description": "Optional end date YYYY-MM-DD (inclusive)."},
            },
            ["student_id"],
        ),
    },
    {
        "name": "search_faqs",
        "description": (
            "Search programme FAQs with a free-text query (e.g. 'how long is a "
            "mentor session'). Returns matching entries best-first with "
            "question, answer and updated_at. Answer the user only from these "
            "results; an empty results list means the FAQs do not answer the "
            "question — say so and suggest asking the coach instead of guessing. "
            "Internal staff FAQs are only returned to coach callers."
        ),
        "parameters": _schema(
            {"query": {"type": "string", "description": "Free-text question, e.g. 'refund policy'."}},
            ["query"],
        ),
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move a future scheduled session to a new time. Requires session_id "
            "and new_datetime as ISO 8601 with timezone (e.g. "
            "2026-12-28T17:30:00+05:30). Only sessions that are still scheduled "
            "and in the future can move, the new time must be at least 12 hours "
            "from now, and it must not overlap the student's other sessions. "
            "The caller must be authorized for that session's student. On "
            "success the new time is visible in list_sessions. Errors: "
            "not_found (no such session), forbidden (not their session), "
            "invalid_request (past/completed/cancelled session, too-soon or "
            "overlapping new time) — explain the message to the user and ask "
            "for a different time if needed."
        ),
        "parameters": _schema(
            {
                "session_id": {"type": "string", "description": "Session ID, e.g. S005."},
                "new_datetime": {
                    "type": "string",
                    "description": "New start, ISO 8601 with timezone, e.g. 2026-12-28T17:30:00+05:30.",
                },
            },
            ["session_id", "new_datetime"],
        ),
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create a task for the student's assigned coach (e.g. mentor change, "
            "timing clash, concern needing coach follow-up). Requires "
            "student_id, a short reason code such as 'mentor_change', and a "
            "summary written for the coach. For teen callers student_id must be "
            "themself; for parents their child. Coaches do not create "
            "escalations (they receive them) and will get forbidden."
        ),
        "parameters": _schema(
            {
                "student_id": {"type": "string", "description": "Student ID, e.g. ST009."},
                "reason": {"type": "string", "description": "Short reason code, e.g. mentor_change."},
                "summary": {"type": "string", "description": "Summary for the coach."},
            },
            ["student_id", "reason", "summary"],
        ),
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint about the programme for a student "
            "(e.g. a workshop was too fast). Requires student_id and the "
            "feedback text. For teen callers student_id must be themself; for "
            "parents their child."
        ),
        "parameters": _schema(
            {
                "student_id": {"type": "string", "description": "Student ID, e.g. ST010."},
                "text": {"type": "string", "description": "The feedback/complaint text."},
            },
            ["student_id", "text"],
        ),
    },
]
