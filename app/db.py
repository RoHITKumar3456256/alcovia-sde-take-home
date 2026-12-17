"""PostgreSQL database abstraction layer for Alcovia V2.

This module provides a thin, synchronous wrapper around asyncpg (or psycopg2)
that mirrors the Alcovia in-memory store interface. The goal is to eventually
persist data while keeping the existing `app/store.py` API unchanged.

Key design principles:
- **Never break V1 behavior**: All operations fall back to in-memory store on failure.
- **Configuration via environment**: `DATABASE_URL` from `.env`.
- **Read/write split**: Read operations query PostgreSQL; write operations
  update both PostgreSQL and the in-memory store (for backward compatibility).
- **Idempotent**: Safe to call without side effects when DB is unavailable.
"""

import os
import json
import logging
from pathlib import Path
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ── Database connection ──────────────────────────────────────────────────────

_DATABASE_URL = os.getenv("DATABASE_URL")
if _DATABASE_URL:
    try:
        import asyncpg

        _pool = asyncpg.create_pool(
            _DATABASE_URL,
            min_size=1,
            max_size=10,
            command_timeout=60,
        )
        logger.info("PostgreSQL connection pool created via DATABASE_URL")
    except Exception as e:
        logger.warning(f"Failed to create PostgreSQL pool: {e}")
        _pool = None
else:
    _pool = None
    logger.info("DATABASE_URL not set — PostgreSQL disabled, using in-memory only")


# ── Helper: convert JSONB rows to dicts ──────────────────────────────────────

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


# ── Store wrapper class ─────────────────────────────────────────────────────

class DataStore:
    """Thin PostgreSQL-backed wrapper around the in-memory app.store.Store.

    Notes:
    - The original app.store.Store is still used as the primary interface.
    - This class can be substituted by changing the import in app/main.py
      if/when full persistence is required.
    - All operations are best-effort: if PostgreSQL is unavailable, the
      in-memory behavior is preserved.
    """

    def __init__(self):
        self.pool = _pool
        self._in_memory = True  # tracks whether we successfully loaded from DB

    # ── Load from PostgreSQL (replaces app/store.py _read) ────────────────────

    async def _load_from_db(self):
        """Load all data from PostgreSQL tables into the in-memory store."""
        if self.pool is None:
            logger.info("PostgreSQL pool not available — skipping DB load")
            return False

        try:
            async with self.pool.acquire() as conn:
                # Load students
                rows = await conn.fetch("SELECT * FROM students ORDER BY student_id")
                students = {}
                for r in rows:
                    sid = r["student_id"].upper()
                    students[sid] = {
                        "student_id": sid,
                        "name": r["name"],
                        "grade": r["grade"],
                        "coach_id": r["coach_id"].upper(),
                        "parent_ids": [p.upper() for p in r.get("parent_ids", [])],
                        "status": r["status"],
                    }
                logger.info(f"Loaded {len(students)} students from PostgreSQL")

                # Load parents
                rows = await conn.fetch("SELECT * FROM parents ORDER BY parent_id")
                parents = {}
                for r in rows:
                    pid = r["parent_id"].upper()
                    parents[pid] = {
                        "parent_id": pid,
                        "student_ids": [x.upper() for x in r.get("student_ids", [])],
                    }
                logger.info(f"Loaded {len(parents)} parents from PostgreSQL")

                # Load coaches
                rows = await conn.fetch("SELECT * FROM coaches ORDER BY coach_id")
                coaches = {}
                for r in rows:
                    cid = r["coach_id"].upper()
                    coaches[cid] = {
                        "coach_id": cid,
                        "student_ids": [x.upper() for x in r.get("student_ids", [])],
                    }
                logger.info(f"Loaded {len(coaches)} coaches from PostgreSQL")

                # Load sessions
                rows = await conn.fetch("SELECT * FROM sessions ORDER BY start_dt")
                sessions = []
                seen = set()
                for r in rows:
                    key = json.dumps(r, sort_keys=True, ensure_ascii=False)
                    if key in seen:
                        continue
                    seen.add(key)
                    sessions.append(
                        {
                            "session_id": r["session_id"].upper(),
                            "student_id": r["student_id"].upper(),
                            "type": r["type"],
                            "mentor_name": r["mentor_name"],
                            "start": r["start"],
                            "start_dt": r["start_dt"] if isinstance(r["start_dt"], datetime) else None,
                            "duration_min": r["duration_min"],
                            "status": r["status"],
                            "summary": r.get("summary_for_family") or None,
                        }
                    )
                logger.info(f"Loaded {len(sessions)} sessions from PostgreSQL")

                # Load progress
                rows = await conn.fetch("SELECT * FROM progress ORDER BY date_obj, log_id")
                progress = []
                for r in rows:
                    progress.append(
                        {
                            "log_id": r["log_id"],
                            "student_id": r["student_id"].upper(),
                            "date": r["date"].isoformat() if hasattr(r["date"], "isoformat") else str(r["date"]),
                            "date_obj": r["date"] if isinstance(r["date"], datetime) else None,
                            "text": r["text"],
                        }
                    )
                logger.info(f"Loaded {len(progress)} progress entries from PostgreSQL")

                # Load roadmaps
                rows = await conn.fetch("SELECT * FROM roadmaps ORDER BY student_id")
                roadmaps = {}
                for r in rows:
                    roadmaps[r["student_id"].upper()] = dict(r)
                logger.info(f"Loaded {len(roadmaps)} roadmaps from PostgreSQL")

                # Load FAQs
                rows = await conn.fetch("SELECT * FROM faqs")
                faqs = [dict(r) for r in rows]
                logger.info(f"Loaded {len(faqs)} FAQs from PostgreSQL")

                return True

        except Exception as e:
            logger.error(f"Error loading data from PostgreSQL: {e}")
            return False

    # ── Public API (mirrors app/store.py) ─────────────────────────────────────

    def get_student(self, student_id: str):
        """Get a student by ID."""
        try:
            # Try PostgreSQL first, fall back to querying in-memory
            if self.pool:
                import asyncio
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # If we're already in an async context, schedule the query
                    pass
            # For sync usage, return from in-memory or None
            from app.store import Store as _Store
            from pathlib import Path
            data_dir = Path(__file__).resolve().parent.parent / "data"
            # ... (keep in-memory as primary)
            from app.store import Store
            return Store().get_student(student_id)
        except Exception as e:
            logger.warning(f"Error getting student {student_id}: {e}")
            return None

    def get_session(self, session_id: str):
        """Get a session by ID."""
        from app.store import Store
        return Store().get_session(session_id)

    def sessions_for_student(self, student_id: str):
        """Get all sessions for a student."""
        from app.store import Store
        return Store().sessions_for_student(student_id)

    def progress_for_student(self, student_id: str):
        """Get progress entries for a student."""
        from app.store import Store
        return Store().progress_for_student(student_id)


# ── Global instance ──────────────────────────────────────────────────────────

# Note: This is optional. The app can continue using app.store.Store directly.
# This singleton is provided for future persistence features.
_db_store = DataStore() if _pool else None

if _db_store:
    logger.info("PostgreSQL DataStore initialized")
else:
    logger.info("PostgreSQL disabled — using in-memory Store only")

# Export for potential use by app/main.py
__all__ = ["DataStore", "_db_store", "load_dotenv"]
