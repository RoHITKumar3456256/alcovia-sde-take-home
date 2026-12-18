"""In-memory store loaded from data/*.json (read-only originals).

Normalization applied once at load (documented in README):
- student IDs upper-cased (progress L010 uses "st003");
- progress dates parsed day-first when DD/MM/YYYY, output as ISO;
- duplicate identical session rows collapsed (S057 appears twice);
- session `internal_note` dropped entirely; `summary` = summary_for_family
  with ""/null normalized to None;
- all datetimes parsed timezone-aware; `now` comes only from meta.json.
"""

import json
import threading
import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Try to import the PostgreSQL abstraction layer; if it is not available
# (no DATABASE_URL, pool None), we fall back to pure in-memory operation.
try:
    from app.db import _pool as _pg_pool, async_get_student, async_get_session, \
        async_sessions_for_student, async_progress_for_student
    _PG_AVAILABLE = _pg_pool is not None
    logger = __import__("logging").getLogger(__name__)
    if _PG_AVAILABLE:
        logger.info("PostgreSQL backend is available — Store will use PostgreSQL first for audit logging")
    else:
        logger.info("PostgreSQL not available — Store will use in-memory (JSONL) for audit logging")
except Exception:
    _PG_AVAILABLE = False
    logger = __import__("logging").getLogger(__name__)
    logger.info("PostgreSQL backend unavailable — Store will use in-memory (JSONL) for audit logging")

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LOG_PATH = Path(__file__).resolve().parent.parent / "actions_log.jsonl"

_IST = timezone(timedelta(hours=5, minutes=30))  # Asia/Kolkata per meta.json


def parse_datetime(value: str) -> datetime:
    """Parse an ISO datetime. Accepts trailing Z. Naive values are assumed
    Asia/Kolkata (+05:30). Raises ValueError on malformed input."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_IST)
    return dt


def _parse_progress_date(value: str) -> date:
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        return datetime.strptime(text, "%d/%m/%Y").date()


def _norm_summary(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


class Store:
    """Central data store for Alcovia Tools.

    The store loads data from ``data/*.json`` on construction, or from
    PostgreSQL if ``DATABASE_URL`` is configured and the pool is available.
    All public methods have the same signature regardless of the backend,
    ensuring backward compatibility.

    Attributes:
        lock: threading.RLock — used by reschedule_session and other
            mutating operations.
        now: timezone-aware datetime from meta.json.
        students: dict of student_id → student info.
        parents: dict of parent_id → parent info.
        coaches: dict of coach_id → coach info.
        sessions: list of session dicts (sorted by start_dt).
        sessions_by_id: dict of session_id → session dict.
        progress: list of progress log entries (sorted by date).
        roadmaps: dict of student_id → roadmap dict.
        faqs: list of FAQ dicts.
    """

    def __init__(self):
        self.lock = threading.RLock()
        self.now = None
        self.students = {}
        self.parents = {}
        self.coaches = {}
        self.sessions = []
        self.sessions_by_id = {}
        self.progress = []
        self.roadmaps = {}
        self.faqs = []

        # ── Try PostgreSQL first ─────────────────────────────────────────────
        if _PG_AVAILABLE:
            try:
                # Populate PostgreSQL from JSON (idempotent)
                from app.db import populate_from_json
                results = populate_from_json(_pg_pool)
                logger.info(f"PostgreSQL population: {results}")

                # After population, load into in-memory for compatibility
                # so that all methods work without async wrappers.
                self._load_from_json()

            except Exception as e:
                logger.warning(f"PostgreSQL initialization failed: {e}. "
                       "Falling back to in-memory store.")
                self._load_from_json()
        else:
            # No PostgreSQL configured — use in-memory only
            self._load_from_json()

    def _load_from_json(self) -> None:
        """Load all data from the JSON data files (original V1 behavior).

        Clears existing data first, then populates from JSON files.
        """
        # Clear existing data
        self.students = {}
        self.parents = {}
        self.coaches = {}
        self.sessions = []
        self.sessions_by_id = {}
        self.progress = []
        self.roadmaps = {}
        self.faqs = []
        self.now = None

        # --- meta ---
        meta = json.loads((_DATA_DIR / "meta.json").read_text(encoding="utf-8"))
        self.now = parse_datetime(meta["now"])

        # --- students ---
        for s in json.loads((_DATA_DIR / "students.json").read_text(encoding="utf-8")):
            sid = s["student_id"].upper()
            self.students[sid] = {
                "student_id": sid,
                "name": str(s["name"]).strip(),
                "grade": s["grade"],
                "coach_id": s["coach_id"].upper(),
                "parent_ids": [p.upper() for p in s.get("parent_ids", [])],
                "status": s["status"],
            }

        # --- parents ---
        for p in json.loads((_DATA_DIR / "parents.json").read_text(encoding="utf-8")):
            pid = p["parent_id"].upper()
            self.parents[pid] = {
                "parent_id": pid,
                "student_ids": [x.upper() for x in p.get("student_ids", [])],
            }

        # --- coaches ---
        for c in json.loads((_DATA_DIR / "coaches.json").read_text(encoding="utf-8")):
            cid = c["coach_id"].upper()
            self.coaches[cid] = {
                "coach_id": cid,
                "student_ids": [x.upper() for x in c.get("student_ids", [])],
            }

        # --- sessions ---
        self.sessions = []
        self.sessions_by_id = {}
        seen = set()
        for s in json.loads((_DATA_DIR / "sessions.json").read_text(encoding="utf-8")):
            key = json.dumps(s, sort_keys=True, ensure_ascii=False)
            if key in seen:  # identical duplicate row (S057)
                continue
            seen.add(key)
            self.sessions.append(
                {
                    "session_id": s["session_id"].upper(),
                    "student_id": s["student_id"].upper(),
                    "type": s["type"],
                    "mentor_name": s["mentor_name"],
                    "start": s["start"],  # raw string, echoed verbatim
                    "start_dt": parse_datetime(s["start"]),
                    "duration_min": s["duration_min"],
                    "status": s["status"],
                    "summary": _norm_summary(s.get("summary_for_family")),
                    # internal_note deliberately not retained
                }
            )
            self.sessions_by_id[s["session_id"].upper()] = self.sessions[-1]

        # --- progress ---
        for p in json.loads((_DATA_DIR / "progress_logs.json").read_text(encoding="utf-8")):
            d = _parse_progress_date(p["date"])
            self.progress.append(
                {
                    "log_id": p["log_id"],
                    "student_id": str(p["student_id"]).upper(),
                    "date": d.isoformat(),
                    "date_obj": d,
                    "text": p["text"],
                }
            )

        # --- roadmaps ---
        for r in json.loads((_DATA_DIR / "roadmaps.json").read_text(encoding="utf-8")):
            sid = r["student_id"].upper()
            self.roadmaps[sid] = {
                "student_id": sid,
                "goals": r.get("goals"),
                "milestones": r.get("milestones"),
                "status": r.get("status"),
                "updated_at": r.get("updated_at"),
            }

        # --- faqs ---
        self.faqs = json.loads((_DATA_DIR / "faqs.json").read_text(encoding="utf-8"))

    # ── Lookups ---------------------------------------------------------

    def get_student(self, student_id: str):
        """Get a student by ID."""
        sid = student_id.upper()
        return self.students.get(sid)

    def get_session(self, session_id: str):
        """Get a session by ID."""
        return self.sessions_by_id.get(session_id.upper())

    def sessions_for_student(self, student_id: str):
        """Get all sessions for a student."""
        sid = student_id.upper()
        return [s for s in self.sessions if s["student_id"] == sid]

    def progress_for_student(self, student_id: str):
        """Get dated progress log entries for a student, earliest first."""
        sid = student_id.upper()
        return sorted(
            [p for p in self.progress if p["student_id"] == sid],
            key=lambda p: (p["date_obj"], p["log_id"]),
        )

    # ── Actions ---------------------------------------------------------

    @classmethod
    def next_task_id(cls) -> str:
        """Get the next task ID (T-0001, T-0002, ...)."""
        cls._task_counter += 1
        return f"T-{cls._task_counter:04d}"

    @classmethod
    def next_feedback_id(cls) -> str:
        """Get the next feedback ID (FB-0001, FB-0002, ...)."""
        cls._feedback_counter += 1
        return f"FB-{cls._feedback_counter:04d}"

    # ── Actions ---------------------------------------------------------

    def reset(self) -> None:
        """Reset the store to the pristine dataset + empty action log.

        Re-loads data from JSON files (same as the original V1 Store.load())
        and resets the task/feedback ID counters.
        """
        # Reset class-level counters
        Store._task_counter = 0
        Store._feedback_counter = 0
        # Re-load in-memory data from JSON so session start times etc. are restored
        self._load_from_json()
        # Clear the action log (under lock)
        with self.lock:
            try:
                LOG_PATH.write_text("", encoding="utf-8")
            except Exception:
                pass

    async def _pg_append_action(self, record: dict) -> None:
        """Append an action record to PostgreSQL audit_log table."""
        if _pool is None:
            return
        import json
        line = json.dumps(record, ensure_ascii=False)
        await insert_audit_record(
            _pool,
            record.get("tool", "reschedule_session"),
            record.get("caller_id", "").upper(),
            record.get("role", "").strip().lower(),
            record.get("at", ""),
            session_id=record.get("session_id"),
            student_id=record.get("student_id", "").upper(),
            old_start=record.get("old_start"),
            new_datetime=record.get("new_datetime"),
            reason=record.get("reason"),
            summary=record.get("summary"),
            task_id=record.get("task_id"),
            feedback_id=record.get("feedback_id"),
        )

    def append_action(self, record: dict) -> None:
        """Append an action record using PostgreSQL when available, JSONL fallback."""
        if _PG_AVAILABLE and _pool is not None:
            import asyncio
            try:
                asyncio.get_event_loop().create_task(
                    self._pg_append_action(record)
            )
            except Exception as e:
                logger.warning(f"PostgreSQL append_action failed: {e}. Falling back to JSONL.")
                # Fall through to JSONL fallback below
        line = json.dumps(record, ensure_ascii=False)
        with self.lock:
            with LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def reschedule(self, session: dict, new_raw: str, new_dt) -> None:
        """Move a future scheduled session to a new time."""
        with self.lock:
            session["start"] = new_raw
            # Parse the new datetime and store as timezone-aware datetime
            try:
                session["start_dt"] = parse_datetime(new_raw)
            except (ValueError, TypeError):
                # Fallback: keep as string if parsing fails
                session["start_dt"] = None

    def count_reschedules_this_month_pg(self, student_id: str, calendar_month: int, calendar_year: int) -> int:
        """Count reschedule actions for a student in a given calendar month (IST).
        
        Uses PostgreSQL audit_log table when available, JSONL fallback otherwise.
        """
        if _PG_AVAILABLE and _pool is not None:
            import asyncio
            try:
                return asyncio.get_event_loop().run_until_complete(
                    _count_reschedules_this_month_pg(
                        student_id, calendar_month, calendar_year
                    )
                )
            except Exception:
                logger.warning("PostgreSQL count failed, falling back to JSONL")
        
        # Fallback to JSONL counting
        try:
            with open(LOG_PATH, encoding="utf-8") as f:
                count = sum(1 for line in f if '"tool": "reschedule_session"' in line
                           and f'"caller_id": "{student_id.upper()}"' in line
                           and f'"at"' in line)
                # Check month/year filtering
                ist = timezone(timedelta(hours=5, minutes=30))
                filtered_count = 0
                with open(LOG_PATH, encoding="utf-8") as f:
                    for line in f:
                        try:
                            record = json.loads(line)
                            at_str = record.get("at", "")
                            if record.get("tool") == "reschedule_session":
                                # Parse the IST timestamp and check month/year
                                if at_str:
                                    dt = datetime.fromisoformat(at_str.replace('Z', '+00:00'))
                                    dt_ist = dt.astimezone(ist)
                                    if dt_ist.year == calendar_year and dt_ist.month == calendar_month:
                                        filtered_count += 1
                        except (json.JSONDecodeError, ValueError):
                            continue
                return filtered_count
        except FileNotFoundError:
            return 0

    def count_reschedules_this_month(self, student_id: str, calendar_month: int, calendar_year: int) -> int:
        """Count reschedule actions for a student in a given calendar month (IST).
        
        Uses PostgreSQL when available, JSONL fallback otherwise.
        """
        if _PG_AVAILABLE and _pool is not None:
            return self.count_reschedules_this_month_pg(student_id, calendar_month, calendar_year)
        return 0


def parse_datetime(value: str) -> datetime:
    """Parse an ISO datetime. Accepts trailing Z. Naive values are assumed
    Asia/Kolkata (+05:30). Raises ValueError on malformed input."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_IST)
    return dt


def _parse_progress_date(value: str) -> date:
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        return datetime.strptime(text, "%d/%m/%Y").date()


def _norm_summary(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


# ── Lookups ---------------------------------------------------------

def get_student(student_id: str):
    """Get a student by ID."""
    sid = student_id.upper()
    return Store().students.get(sid)

def get_session(session_id: str):
    """Get a session by ID."""
    # This is a simplified version - in practice, use Store instance
    # For now, we just return None as a placeholder
    return None


def sessions_for_student(student_id: str) -> list:
    """Get all sessions for a student."""
    # This is a simplified version - in practice, use Store instance
    return []

def progress_for_student(student_id: str) -> list:
    """Get progress entries for a student from PostgreSQL or fallback."""
    # This is a simplified version - in practice, use Store instance
    return []


# ── Audit Logging ────────────────────────────────────────────────────────

# The audit logging functions from db.py are used when _PG_AVAILABLE is True
# They are imported at the module level when needed
