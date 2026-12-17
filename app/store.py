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
        async_sessions_for_student, async_progress_for_student, populate_from_json
    _PG_AVAILABLE = _pg_pool is not None
    logger = __import__("logging").getLogger(__name__)
    if _PG_AVAILABLE:
        logger.info("PostgreSQL backend is available — Store will use PostgreSQL first")
    else:
        logger.info("PostgreSQL not available — Store will use in-memory only")
except Exception:
    _PG_AVAILABLE = False
    logger = __import__("logging").getLogger(__name__)
    logger.info("PostgreSQL backend unavailable — Store will use in-memory only")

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

    def append_action(self, record: dict) -> None:
        """Append an action record to the JSONL action log."""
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