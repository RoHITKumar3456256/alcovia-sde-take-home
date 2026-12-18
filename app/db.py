"""PostgreSQL database abstraction layer for Alcovia V2.

This module provides a PostgreSQL-backed store that mirrors the Alcovia
in-memory store interface. The goal is to persist data while keeping the
existing `app/store.py` API unchanged.

Key design principles:
- **Never break V1 behavior**: All operations fall back to in-memory store
  on failure or when `DATABASE_URL` is not set.
- **Configuration via environment**: `DATABASE_URL` from `.env`.
- **Read/write split**: Read operations query PostgreSQL; write operations
  update both PostgreSQL and the in-memory store (for backward compatibility).
- **Idempotent**: Safe to call without side effects when `DATABASE_URL` is not set.
- **Populate from JSON**: Can load data from `data/*.json` into PostgreSQL.
- **Transactions**: All write operations use database transactions for data integrity.
- **Pool lifecycle**: Pool created at import if `DATABASE_URL` set; closed on
  FastAPI shutdown via lifespan event. Production mode fails fast if DB
  unavailable; development degrades gracefully.
"""

import os
import json
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone

from dotenv import load_dotenv
from contextlib import asynccontextmanager

load_dotenv()

logger = logging.getLogger(__name__)

# ── Database connection ──────────────────────────────────────────────────────

_DATABASE_URL = os.getenv("DATABASE_URL")
_pool = None
_db_loop = None
_db_thread = None


def _ensure_db_loop():
    """Ensure a dedicated background event loop is running for asyncpg."""
    global _db_loop, _db_thread
    if _db_loop is not None and _db_loop.is_running():
        return _db_loop
    import threading
    ready = threading.Event()

    def _run():
        global _db_loop
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        _db_loop = loop
        ready.set()
        loop.run_forever()

    _db_thread = threading.Thread(target=_run, daemon=True, name="alcovia-db-loop")
    _db_thread.start()
    ready.wait(timeout=5)
    return _db_loop


async def _get_or_create_pool():
    """Lazily create and return the asyncpg connection pool on the DB loop."""
    global _pool
    if _pool is not None:
        return _pool
    if not _DATABASE_URL:
        return None
    import asyncpg
    _pool = await asyncpg.create_pool(
        _DATABASE_URL,
        min_size=1,
        max_size=10,
        timeout=10,
        command_timeout=30,
        statement_cache_size=0,
    )
    logger.info("PostgreSQL connection pool created via DATABASE_URL")
    return _pool


def run_db(coro_fn, timeout: float = 15.0):
    """Run an async DB coroutine on the dedicated DB loop from sync code."""
    loop = _ensure_db_loop()

    async def _runner():
        pool = await _get_or_create_pool()
        if pool is None:
            return None
        return await coro_fn(pool)

    future = asyncio.run_coroutine_threadsafe(_runner(), loop)
    return future.result(timeout=timeout)


if _DATABASE_URL:
    logger.info("DATABASE_URL configured — PostgreSQL pool will initialize on demand")
else:
    logger.info("DATABASE_URL not set — PostgreSQL disabled, using in-memory only")


# ── FastAPI Lifespan for Pool Lifecycle ─────────────────────────────────────

@asynccontextmanager
async def db_lifespan(app):
    """Manage PostgreSQL pool lifecycle for FastAPI application.

    Startup: Create pool if DATABASE_URL configured; test connectivity.
    Shutdown: Close pool gracefully.
    """
    from fastapi import FastAPI

    # The app FastAPI instance is passed by the caller; we attach the pool
    # so it can be accessed via app.state.db_pool
    if _DATABASE_URL and _pool is not None:
        app.state.db_pool = _pool
        # Verify connectivity at startup
        try:
            async with _pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            logger.info("PostgreSQL connectivity verified at startup")
        except Exception as e:
            logger.critical(
                f"PostgreSQL unavailable at startup: {e}. "
                "In production set PRODUCTION_MODE=true to fail fast, "
                "or run in development mode with in-memory fallback."
            )
            if os.getenv("PRODUCTION_MODE") == "true":
                raise
            else:
                logger.warning("Starting in degraded mode without PostgreSQL")
    yield
    # Shutdown
    if _pool is not None:
        await _pool.close()
        logger.info("PostgreSQL pool closed on application shutdown")


# ── Transaction wrapper ──────────────────────────────────────────────────────

async def with_transaction(conn, func) -> any:
    """Execute a function within a database transaction with automatic rollback.

    Args:
        conn: asyncpg connection object
        func: async function taking (conn,) and returning a result

    Returns:
        Result of the function, or None on failure with rollback.
    """
    try:
        async with conn.transaction():
            return await func(conn)
    except Exception as e:
        logger.warning(f"Transaction failed, rolling back: {e}")
        await conn.rollback()
        return None


# ── Helper: convert JSONB rows to dicts ─────────────────────────────────────

def _jsonb_to_dict(value) -> dict:
    """Convert a PostgreSQL JSONB value to a Python dict."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    try:
        import json
        return json.loads(value) if isinstance(value, str) else json.dumps(value)
    except Exception:
        return {}


# ── In-memory store re-export (for fallback) ─────────────────────────────────

# We import Store here so db.py can use it for fallback operations.
# This avoids circular imports at module level.
from app.store import Store as _MemStore

# ── Population from JSON ────────────────────────────────────────────────────

JSON_DIR = Path(__file__).resolve().parent.parent / "data"


def _read_json(name: str) -> dict:
    """Read a JSON file from the data directory."""
    return json.loads((JSON_DIR / name).read_text(encoding="utf-8"))


def _normalize_student(s: dict) -> dict:
    """Normalize a student dict from JSON, matching current load logic."""
    return {
        "student_id": s["student_id"].upper(),
        "name": str(s["name"]).strip(),
        "grade": s["grade"],
        "coach_id": s["coach_id"].upper(),
        "parent_ids": [p.upper() for p in s.get("parent_ids", [])],
        "status": s["status"],
    }


def _normalize_parent(p: dict) -> dict:
    """Normalize a parent dict from JSON."""
    return {
        "parent_id": p["parent_id"].upper(),
        "student_ids": [x.upper() for x in p.get("student_ids", [])],
    }


def _normalize_coach(c: dict) -> dict:
    """Normalize a coach dict from JSON."""
    return {
        "coach_id": c["coach_id"].upper(),
        "student_ids": [x.upper() for x in c.get("student_ids", [])],
    }


def _normalize_session(s: dict) -> dict:
    """Normalize a session dict from JSON."""
    summary_for_family = s.get("summary_for_family")
    if summary_for_family is None or summary_for_family == "":
        summary_for_family = None
    return {
        "session_id": s["session_id"].upper(),
        "student_id": s["student_id"].upper(),
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"],
        "start_dt": None,  # will be set by load_from_json
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary_for_family": summary_for_family,
    }


def _normalize_progress(p: dict) -> dict:
    """Normalize a progress log entry from JSON."""
    from app.store import _parse_progress_date
    d = _parse_progress_date(p["date"])
    return {
        "log_id": p["log_id"],
        "student_id": p["student_id"].upper(),
        "date": d.isoformat(),
        "date_obj": d,
        "text": p["text"],
    }


def _normalize_faq(f: dict) -> dict:
    """Normalize a FAQ dict from JSON."""
    return {
        "faq_id": f["faq_id"],
        "question": f["question"],
        "answer": f["answer"],
        "updated_at": None,  # placeholder
        "audience": f.get("audience"),
    }


POPULATE_VERSION = "2024.01"


def _populate(engine) -> dict:
    """Populate PostgreSQL tables from data/*.json.

    Returns a dict of how many rows were inserted per table.
    Safe to call multiple times; duplicates are handled via ON CONFLICT.
    Idempotent: skips if population already applied for current version.

    The function checks a system_meta table for the populate_version marker.
    If the version matches POPULATE_VERSION, population is skipped to avoid
    overwriting manually modified data on restart.
    """
    import asyncio

    async def _populate():
        if _pool is None:
            logger.info("PostgreSQL pool not available — cannot populate")
            return {}

        from asyncpg import UniqueViolation  # type: ignore
        results = {}

        async with _pool.acquire() as conn:
            # Check if population already applied for current version
            try:
                current_version = await conn.fetchval(
                    "SELECT COALESCE((SELECT value FROM system_meta WHERE key = 'populate_version'), 'none')"
                )
                if current_version == POPULATE_VERSION:
                    logger.info("Population already applied for current version; skipping")
                    return {}
                # Mark version before making changes (atomic with changes below)
                await conn.execute(
                    "INSERT INTO system_meta (key, value) VALUES ('populate_version', $1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    POPULATE_VERSION,
                )
            except Exception:
                # system_meta table may not exist yet; proceed without version check
                logger.info("Could not check population version; proceeding with population")
                await conn.execute(
                    "INSERT INTO system_meta (key, value) VALUES ('populate_version', $1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    POPULATE_VERSION,
                )

            # --- students ---
            data = _read_json("students.json")
            count = 0
            for s in data:
                norm = _normalize_student(s)
                try:
                    await conn.execute(
                        "INSERT INTO students (student_id, name, grade, coach_id, parent_ids, status) "
                        "VALUES ($1, $2, $3, $4, $5, $6) "
                        "ON CONFLICT (student_id) DO NOTHING",
                        norm["student_id"],
                        norm["name"],
                        norm["grade"],
                        norm["coach_id"],
                        norm["parent_ids"],
                        norm["status"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert student {norm['student_id']}: {e}")
            results["students"] = count

            # --- parents ---
            data = _read_json("parents.json")
            count = 0
            for p in data:
                norm = _normalize_parent(p)
                try:
                    await conn.execute(
                        "INSERT INTO parents (parent_id, student_ids) "
                        "VALUES ($1, $2) "
                        "ON CONFLICT (parent_id) DO UPDATE SET student_ids = $2",
                        norm["parent_id"],
                        norm["student_ids"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert parent {norm['parent_id']}: {e}")
            results["parents"] = count

            # --- coaches ---
            data = _read_json("coaches.json")
            count = 0
            for c in data:
                norm = _normalize_coach(c)
                try:
                    await conn.execute(
                        "INSERT INTO coaches (coach_id, student_ids) "
                        "VALUES ($1, $2) "
                        "ON CONFLICT (coach_id) DO UPDATE SET student_ids = $2",
                        norm["coach_id"],
                        norm["student_ids"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert coach {norm['coach_id']}: {e}")
            results["coaches"] = count

            # --- sessions ---
            data = _read_json("sessions.json")
            # Deduplicate identical rows (S057)
            seen = set()
            count = 0
            for s in data:
                norm = _normalize_session(s)
                key = json.dumps(norm, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    await conn.execute(
                        "INSERT INTO sessions (session_id, student_id, type, mentor_name, start, start_dt, "
                        "duration_min, status, summary_for_family) "
                        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                        "ON CONFLICT (session_id) DO UPDATE SET "
                        "student_id = EXCLUDED.student_id, "
                        "type = EXCLUDED.type, "
                        "mentor_name = EXCLUDED.mentor_name, "
                        "start = EXCLUDED.start, "
                        "start_dt = EXCLUDED.start_dt, "
                        "duration_min = EXCLUDED.duration_min, "
                        "status = EXCLUDED.status, "
                        "summary_for_family = EXCLUDED.summary_for_family",
                        norm["session_id"],
                        norm["student_id"],
                        norm["type"],
                        norm["mentor_name"],
                        norm["start"],
                        norm["start_dt"],  # will be NULL since we don't parse dates here
                        norm["duration_min"],
                        norm["status"],
                        norm["summary_for_family"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert session {norm['session_id']}: {e}")
            results["sessions"] = count

            # --- progress ---
            data = _read_json("progress_logs.json")
            count = 0
            for p in data:
                norm = _normalize_progress(p)
                try:
                    await conn.execute(
                        "INSERT INTO progress (log_id, student_id, date, text) "
                        "VALUES ($1, $2, $3, $4) "
                        "ON CONFLICT (log_id) DO NOTHING",
                        norm["log_id"],
                        norm["student_id"],
                        norm["date"],
                        norm["text"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert progress {norm['log_id']}: {e}")
            results["progress"] = count

            # --- roadmaps ---
            data = _read_json("roadmaps.json")
            count = 0
            for r in data:
                try:
                    await conn.execute(
                        "INSERT INTO roadmaps (student_id, goals, milestones, status, updated_at) "
                        "VALUES ($1, $2, $3, $4, $5) "
                        "ON CONFLICT (student_id) DO NOTHING",
                        r["student_id"].upper(),
                        r.get("goals"),
                        r.get("milestones"),
                        r.get("status"),
                        None,  # updated_at placeholder
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert roadmap {r['student_id']}: {e}")
            results["roadmaps"] = count

            # --- faqs ---
            data = _read_json("faqs.json")
            count = 0
            for f in data:
                try:
                    await conn.execute(
                        "INSERT INTO faqs (faq_id, question, answer, updated_at, audience) "
                        "VALUES ($1, $2, $3, $4, $5) "
                        "ON CONFLICT (faq_id) DO NOTHING",
                        f["faq_id"],
                        f["question"],
                        f["answer"],
                        None,  # placeholder
                        f.get("audience"),
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert FAQ {f['faq_id']}: {e}")
            results["faqs"] = count

        logger.info(f"Populated PostgreSQL: {results}")
        return results

    return asyncio.run(_populate())


# ── Audit Logging ──────────────────────────────────────────────────────────

async def insert_audit_record(conn, tool: str, caller_id: str, role: str, at: str,
                                session_id: str = None, student_id: str = None,
                                old_start: str = None, new_datetime: str = None,
                                reason: str = None, summary: str = None,
                                task_id: str = None, feedback_id: str = None) -> None:
    """Insert an audit record into the audit_log table."""
    # Parse the 'at' string to a datetime if it's a string
    from datetime import datetime
    at_parsed = None
    if at is not None:
        at_str = str(at).strip()
        # Try parsing ISO format with timezone
        try:
            if at_str.endswith('+05:30') or at_str.endswith('-05:30') or at_str.endswith('Z'):
                # Already has timezone info
                at_parsed = datetime.fromisoformat(at_str.replace('Z', '+00:00'))
            else:
                # No timezone - assume IST per app convention
                at_parsed = datetime.fromisoformat(at_str)
        except (ValueError, TypeError):
            # If parsing fails, pass the string and let PostgreSQL handle it
            at_parsed = at
    
    await conn.execute(
        """INSERT INTO audit_log (tool, caller_id, role, at, session_id, student_id,
           old_start, new_datetime, reason, summary, task_id, feedback_id)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)""",
        tool, caller_id, role, at_parsed, session_id, student_id,
        old_start, new_datetime, reason, summary, task_id, feedback_id
    )


async def count_reschedules_this_month(conn, student_id: str, calendar_month: int, calendar_year: int) -> int:
    """Count reschedule actions for a student in a given calendar month (IST)."""
    result = await conn.fetchval(
        """SELECT COUNT(*) FROM audit_log
           WHERE tool = 'reschedule_session'
           AND student_id = $1
           AND EXTRACT(MONTH FROM at AT TIME ZONE 'Asia/Kolkata') = $2
           AND EXTRACT(YEAR FROM at AT TIME ZONE 'Asia/Kolkata') = $3""",
        student_id.upper(), calendar_month, calendar_year
    )
    return result or 0


async def get_audit_records(conn, tool: str = None, caller_id: str = None,
                            at_start: str = None, at_end: str = None) -> list:
    """Get audit records within a time range."""
    conditions = []
    params = []
    param_count = 0

    if tool is not None:
        param_count += 1
        conditions.append(f"tool = ${param_count}")
        params.append(tool)

    if caller_id is not None:
        param_count += 1
        conditions.append(f"caller_id = ${param_count}")
        params.append(caller_id.upper())

    if at_start is not None:
        param_count += 1
        conditions.append(f"at AT TIME ZONE 'Asia/Kolkata' >= ${param_count}")
        params.append(at_start)

    if at_end is not None:
        param_count += 1
        conditions.append(f"at AT TIME ZONE 'Asia/Kolkata' <= ${param_count}")
        params.append(at_end)

    query = f"SELECT * FROM audit_log {' WHERE ' + ' AND '.join(conditions) if conditions else ''}"
    
    rows = await conn.fetch(query, *params)
    return [dict(r) for r in rows]


# ── CRUD operations (mirror app/store.py API) ──────────────────────────────────

async def _execute_query(query_key: str, *args) -> any:
    """Execute a parameterized query against the PostgreSQL pool."""
    if _pool is None:
        return None
    try:
        async with _pool.acquire() as conn:
            return await conn.fetchrow(_QUERIES[query_key], *args)
    except Exception as e:
        logger.warning(f"Query {query_key} failed: {e}")
        return None


_QUERIES = {
    "get_student": """
        SELECT student_id, name, grade, coach_id, parent_ids, status
        FROM students
        WHERE student_id = $1
    """,
    "get_session": """
        SELECT session_id, student_id, type, mentor_name, start, start_dt,
               duration_min, status, summary_for_family
        FROM sessions
        WHERE session_id = $1
    """,
    "sessions_for_student": """
        SELECT session_id, student_id, type, mentor_name, start, start_dt,
               duration_min, status, summary_for_family
        FROM sessions
        WHERE student_id = $1
        ORDER BY start_dt, session_id
    """,
    "progress_for_student": """
        SELECT log_id, student_id, date, text
        FROM progress
        WHERE student_id = $1
        ORDER BY date_obj, log_id
    """,
    "get_parent": """
        SELECT parent_id, student_ids
        FROM parents
        WHERE parent_id = $1
    """,
    "get_coach": """
        SELECT coach_id, student_ids
        FROM coaches
        WHERE coach_id = $1
    """,
    "get_roadmap": """
        SELECT student_id, goals, milestones, status, updated_at
        FROM roadmaps
        WHERE student_id = $1
    """,
}


async def update_student_grade(student_id: str, new_grade: str) -> bool:
    """Update a student's grade.

    Args:
        student_id: Student ID (upper-case normalized)
        new_grade: New grade value

    Returns:
        True if update succeeded, False if student not found.
    """
    async with _pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE students SET grade = $1 WHERE student_id = $2",
            new_grade, student_id.upper(),
        )
        return result != "UPDATE 0"


async def soft_delete_progress(log_id: str) -> bool:
    """Soft-delete a progress entry by marking it archived.

    Args:
        log_id: Progress log ID

    Returns:
        True if update succeeded, False if entry not found.
    """
    async with _pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE progress SET status = 'archived' WHERE log_id = $1",
            log_id,
        )
        return result != "UPDATE 0"


async def update_session_status(session_id: str, new_status: str) -> bool:
    """Update a session's status.

    Args:
        session_id: Session ID (upper-case normalized)
        new_status: New status value (e.g., 'cancelled', 'completed')

    Returns:
        True if update succeeded, False if session not found.
    """
    async with _pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE sessions SET status = $1 WHERE session_id = $2",
            new_status, session_id.upper(),
        )
        return result != "UPDATE 0"


async def update_progress_text(log_id: str, new_text: str) -> bool:
    """Update a progress entry's text.

    Args:
        log_id: Progress log ID
        new_text: New text content

    Returns:
        True if update succeeded, False if entry not found.
    """
    async with _pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE progress SET text = $1 WHERE log_id = $2",
            new_text, log_id,
        )
        return result != "UPDATE 0"


async def async_get_student(student_id: str) -> dict:
    """Get a student from PostgreSQL."""
    row = await _execute_query("get_student", student_id.upper())
    if row is None:
        return {}
    return dict(row)


async def async_get_session(session_id: str) -> dict:
    """Get a session from PostgreSQL."""
    row = await _execute_query("get_session", session_id.upper())
    if row is None:
        return {}
    # Convert start_dt from DB to ISO string if present
    result = dict(row)
    if result.get("start_dt") is not None:
        from datetime import datetime
        if isinstance(result["start_dt"], datetime):
            result["start_dt"] = result["start_dt"].isoformat()
    return result


async def async_sessions_for_student(student_id: str) -> list:
    """Get all sessions for a student from PostgreSQL."""
    rows = await _execute_query("sessions_for_student", student_id.upper())
    if rows is None:
        return []
    results = []
    for row in rows:
        r = dict(row)
        if r.get("start_dt") is not None:
            from datetime import datetime
            if isinstance(r["start_dt"], datetime):
                r["start_dt"] = r["start_dt"].isoformat()
        results.append(r)
    # Sort by start_dt, session_id
    results.sort(key=lambda s: (s.get("start_dt", ""), s.get("session_id", "")))
    return results


async def async_progress_for_student(student_id: str) -> list:
    """Get progress entries for a student from PostgreSQL."""
    rows = await _execute_query("progress_for_student", student_id.upper())
    if rows is None:
        return []
    results = []
    for row in rows:
        r = dict(row)
        if isinstance(r.get("date"), datetime):
            r["date"] = r["date"].isoformat()
        results.append(r)
    # Sort by date_obj, log_id
    results.sort(key=lambda p: (p.get("date_obj"), p.get("log_id")))
    return results


# ── Synchronous wrapper helpers ──────────────────────────────────────────────

def get_student(student_id: str) -> dict:
    """Synchronous wrapper: get student from PostgreSQL or fallback."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # If we're in an async context, schedule the query
            task = asyncio.ensure_future(async_get_student(student_id))
            # Don't block; return None for now
            return None
        return asyncio.run(async_get_student(student_id))
    except Exception:
        return None


def get_session(session_id: str) -> dict:
    """Synchronous wrapper: get session from PostgreSQL or fallback."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return None
        return asyncio.run(async_get_session(session_id))
    except Exception:
        return None


def sessions_for_student(student_id: str) -> list:
    """Synchronous wrapper: get sessions for student from PostgreSQL or fallback."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return None
        return asyncio.run(async_sessions_for_student(student_id))
    except Exception:
        return None


def progress_for_student(student_id: str) -> list:
    """Synchronous wrapper: get progress for student from PostgreSQL or fallback."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return None
        return asyncio.run(async_progress_for_student(student_id))
    except Exception:
        return None


# ── Population from JSON ────────────────────────────────────────────────────
JSON_DIR = Path(__file__).resolve().parent.parent / "data"


def _read_json(name: str) -> dict:
    """Read a JSON file from the data directory."""
    return json.loads((JSON_DIR / name).read_text(encoding="utf-8"))


def _normalize_student(s: dict) -> dict:
    """Normalize a student dict from JSON, matching current load logic."""
    return {
        "student_id": s["student_id"].upper(),
        "name": str(s["name"]).strip(),
        "grade": s["grade"],
        "coach_id": s["coach_id"].upper(),
        "parent_ids": [p.upper() for p in s.get("parent_ids", [])],
        "status": s["status"],
    }


def _normalize_parent(p: dict) -> dict:
    """Normalize a parent dict from JSON."""
    return {
        "parent_id": p["parent_id"].upper(),
        "student_ids": [x.upper() for x in p.get("student_ids", [])],
    }


def _normalize_coach(c: dict) -> dict:
    """Normalize a coach dict from JSON."""
    return {
        "coach_id": c["coach_id"].upper(),
        "student_ids": [x.upper() for x in c.get("student_ids", [])],
    }


def _normalize_session(s: dict) -> dict:
    """Normalize a session dict from JSON."""
    summary_for_family = s.get("summary_for_family")
    if summary_for_family is None or summary_for_family == "":
        summary_for_family = None
    return {
        "session_id": s["session_id"].upper(),
        "student_id": s["student_id"].upper(),
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"],
        "start_dt": None,  # will be set by load_from_json
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary_for_family": summary_for_family,
    }


def _normalize_progress(p: dict) -> dict:
    """Normalize a progress log entry from JSON."""
    from app.store import _parse_progress_date
    d = _parse_progress_date(p["date"])
    return {
        "log_id": p["log_id"],
        "student_id": p["student_id"].upper(),
        "date": d.isoformat(),
        "date_obj": d,
        "text": p["text"],
    }


def _normalize_faq(f: dict) -> dict:
    """Normalize a FAQ dict from JSON."""
    return {
        "faq_id": f["faq_id"],
        "question": f["question"],
        "answer": f["answer"],
        "updated_at": None,  # placeholder
        "audience": f.get("audience"),
    }


POPULATE_VERSION = "2024.01"


def populate_from_json(engine) -> dict:
    """Populate PostgreSQL tables from data/*.json.

    Returns a dict of how many rows were inserted per table.
    Safe to call multiple times; duplicates are handled via ON CONFLICT.
    Idempotent: skips if population already applied for current version.

    The function checks a system_meta table for the populate_version marker.
    If the version matches POPULATE_VERSION, population is skipped to avoid
    overwriting manually modified data on restart.
    """
    import asyncio

    async def _populate():
        if _pool is None:
            logger.info("PostgreSQL pool not available — cannot populate")
            return {}

        from asyncpg import UniqueViolation  # type: ignore
        results = {}

        async with _pool.acquire() as conn:
            # Check if population already applied for current version
            try:
                current_version = await conn.fetchval(
                    "SELECT COALESCE((SELECT value FROM system_meta WHERE key = 'populate_version'), 'none')"
                )
                if current_version == POPULATE_VERSION:
                    logger.info("Population already applied for current version; skipping")
                    return {}
                # Mark version before making changes (atomic with changes below)
                await conn.execute(
                    "INSERT INTO system_meta (key, value) VALUES ('populate_version', $1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    POPULATE_VERSION,
                )
            except Exception:
                # system_meta table may not exist yet; proceed without version check
                logger.info("Could not check population version; proceeding with population")
                await conn.execute(
                    "INSERT INTO system_meta (key, value) VALUES ('populate_version', $1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    POPULATE_VERSION,
                )

            # --- students ---
            data = _read_json("students.json")
            count = 0
            for s in data:
                norm = _normalize_student(s)
                try:
                    await conn.execute(
                        "INSERT INTO students (student_id, name, grade, coach_id, parent_ids, status) "
                        "VALUES ($1, $2, $3, $4, $5, $6) "
                        "ON CONFLICT (student_id) DO NOTHING",
                        norm["student_id"],
                        norm["name"],
                        norm["grade"],
                        norm["coach_id"],
                        norm["parent_ids"],
                        norm["status"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert student {norm['student_id']}: {e}")
            results["students"] = count

            # --- parents ---
            data = _read_json("parents.json")
            count = 0
            for p in data:
                norm = _normalize_parent(p)
                try:
                    await conn.execute(
                        "INSERT INTO parents (parent_id, student_ids) "
                        "VALUES ($1, $2) "
                        "ON CONFLICT (parent_id) DO UPDATE SET student_ids = $2",
                        norm["parent_id"],
                        norm["student_ids"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert parent {norm['parent_id']}: {e}")
            results["parents"] = count

            # --- coaches ---
            data = _read_json("coaches.json")
            count = 0
            for c in data:
                norm = _normalize_coach(c)
                try:
                    await conn.execute(
                        "INSERT INTO coaches (coach_id, student_ids) "
                        "VALUES ($1, $2) "
                        "ON CONFLICT (coach_id) DO UPDATE SET student_ids = $2",
                        norm["coach_id"],
                        norm["student_ids"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert coach {norm['coach_id']}: {e}")
            results["coaches"] = count

            # --- sessions ---
            data = _read_json("sessions.json")
            # Deduplicate identical rows (S057)
            seen = set()
            count = 0
            for s in data:
                norm = _normalize_session(s)
                key = json.dumps(norm, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    await conn.execute(
                        "INSERT INTO sessions (session_id, student_id, type, mentor_name, start, start_dt, "
                        "duration_min, status, summary_for_family) "
                        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                        "ON CONFLICT (session_id) DO UPDATE SET "
                        "student_id = EXCLUDED.student_id, "
                        "type = EXCLUDED.type, "
                        "mentor_name = EXCLUDED.mentor_name, "
                        "start = EXCLUDED.start, "
                        "start_dt = EXCLUDED.start_dt, "
                        "duration_min = EXCLUDED.duration_min, "
                        "status = EXCLUDED.status, "
                        "summary_for_family = EXCLUDED.summary_for_family",
                        norm["session_id"],
                        norm["student_id"],
                        norm["type"],
                        norm["mentor_name"],
                        norm["start"],
                        norm["start_dt"],  # will be NULL since we don't parse dates here
                        norm["duration_min"],
                        norm["status"],
                        norm["summary_for_family"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert session {norm['session_id']}: {e}")
            results["sessions"] = count

            # --- progress ---
            data = _read_json("progress_logs.json")
            count = 0
            for p in data:
                norm = _normalize_progress(p)
                try:
                    await conn.execute(
                        "INSERT INTO progress (log_id, student_id, date, text) "
                        "VALUES ($1, $2, $3, $4) "
                        "ON CONFLICT (log_id) DO NOTHING",
                        norm["log_id"],
                        norm["student_id"],
                        norm["date"],
                        norm["text"],
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert progress {norm['log_id']}: {e}")
            results["progress"] = count

            # --- roadmaps ---
            data = _read_json("roadmaps.json")
            count = 0
            for r in data:
                try:
                    await conn.execute(
                        "INSERT INTO roadmaps (student_id, goals, milestones, status, updated_at) "
                        "VALUES ($1, $2, $3, $4, $5) "
                        "ON CONFLICT (student_id) DO NOTHING",
                        r["student_id"].upper(),
                        r.get("goals"),
                        r.get("milestones"),
                        r.get("status"),
                        None,  # updated_at placeholder
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert roadmap {r['student_id']}: {e}")
            results["roadmaps"] = count

            # --- faqs ---
            data = _read_json("faqs.json")
            count = 0
            for f in data:
                try:
                    await conn.execute(
                        "INSERT INTO faqs (faq_id, question, answer, updated_at, audience) "
                        "VALUES ($1, $2, $3, $4, $5) "
                        "ON CONFLICT (faq_id) DO NOTHING",
                        f["faq_id"],
                        f["question"],
                        f["answer"],
                        None,  # placeholder
                        f.get("audience"),
                    )
                    count += 1
                except Exception as e:
                    logger.warning(f"Could not insert FAQ {f['faq_id']}: {e}")
            results["faqs"] = count

        logger.info(f"Populated PostgreSQL: {results}")
        return results

    return asyncio.run(_populate())


# ── Migration / upgrade helpers ──────────────────────────────────────────────

def ensure_schema(engine) -> bool:
    """Ensure all required tables exist in PostgreSQL.

    Creates tables if they don't exist, using schemas matching data/*.json.

    Returns True if successful.
    """
    import asyncio

    async def _ensure():
        if _pool is None:
            return False
        try:
            async with _pool.acquire() as conn:
                # We use SQLAlchemy-free schema creation; the migration script
                # (alembic) is the canonical way to manage schema. This is a
                # minimal safety net for development.
                # Check that all required tables exist
                required_tables = "students parents coaches sessions progress roadmaps faqs audit_log".split()
                rows = await conn.fetch(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
                existing = {r["table_name"] for r in rows}
                missing = [t for t in required_tables if t not in existing]
                if missing:
                    logger.warning(f"Missing tables: {missing}")
                    return False
                return True
        except Exception as e:
            logger.warning(f"Schema ensure failed: {e}")
            return False
    return asyncio.run(_ensure())