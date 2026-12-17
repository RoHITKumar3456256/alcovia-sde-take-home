"""Centralized authorization — the single place privacy rules live.

Every tool handler calls these helpers before touching student data.
Rules:
- teen    -> only themself (caller_id is their student_id)
- parent  -> only linked children (union of parents.json links and
             students.json parent_ids; the two agree in this dataset)
- coach   -> only assigned students (union of coaches.json and
             students.json coach_id)

Caller identity must exist and match the role namespace; anything else
(missing fields -> invalid_request; unknown/mismatched -> forbidden).
Mentors have no valid role and are always refused.
Escalate/log_feedback are teen/parent actions only: escalations are
addressed *to* the coach, and the assignment gives no basis for
coach-initiated escalation/feedback, so coaches are refused there.
"""

from dataclasses import dataclass

from .errors import forbidden, invalid_request

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    caller_id: str  # canonical upper-case ID
    role: str


def authenticate(store, caller_id, role) -> Caller:
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise invalid_request("caller_id is required and must be a non-empty string")
    if not isinstance(role, str) or not role.strip():
        raise invalid_request("role is required and must be one of: teen, parent, coach")
    role = role.strip().lower()
    if role not in ROLES:
        raise invalid_request("role must be one of: teen, parent, coach")
    cid = caller_id.strip().upper()
    if role == "teen" and cid not in store.students:
        raise forbidden("caller_id does not match any teen account")
    if role == "parent" and cid not in store.parents:
        raise forbidden("caller_id does not match any parent account")
    if role == "coach" and cid not in store.coaches:
        raise forbidden("caller_id does not match any coach account")
    return Caller(caller_id=cid, role=role)


def allowed_student_ids(store, caller: Caller) -> set:
    if caller.role == "teen":
        return {caller.caller_id}
    if caller.role == "parent":
        ids = set(store.parents[caller.caller_id]["student_ids"])
        ids |= {
            sid for sid, s in store.students.items() if caller.caller_id in s["parent_ids"]
        }
        return ids
    # coach
    ids = set(store.coaches[caller.caller_id]["student_ids"])
    ids |= {sid for sid, s in store.students.items() if s["coach_id"] == caller.caller_id}
    return ids


def can_access(store, caller: Caller, student_id: str) -> bool:
    return student_id.upper() in allowed_student_ids(store, caller)


def require_student_access(store, caller: Caller, student_id: str) -> None:
    """Raise forbidden unless caller may act for this student."""
    if not can_access(store, caller, student_id):
        raise forbidden(
            f"{caller.role} {caller.caller_id} is not authorized for student "
            f"{student_id.upper()}"
        )


def require_family_action(caller: Caller) -> None:
    """Escalate/feedback: teen (self) or parent (child) only."""
    if caller.role == "coach":
        raise forbidden(
            "coaches receive escalations and do not create them via this tool; "
            "contact the coach directly"
        )
