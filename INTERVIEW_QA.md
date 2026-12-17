# Alcovia SDE — Interview Q&A (30 Technical Questions)

**Purpose**: Technical interview preparation — 30 questions with clear, concise answers
**based on the Alcovia SDE codebase at production-v2 (fd031da).**

---

## Architecture & Design

### Q1: What contract does the Alcovia backend expose?
**A**: The backend exposes a single `POST /tools/<tool_name>` endpoint. The request body
must be JSON with three fields: `caller_id` (string), `role` (teen/parent/coach), and
`args` (object). The response is always `{ok: bool, data: dict|error: {code: string,
message: string}}` — no framework 422 errors, always an envelope.

### Q2: How many tools are integrated, and what are they?
**A**: Eight tools are integrated:
- `list_students` — list students filtered by role authorization
- `get_roadmap` — get a student's roadmap (requires student_id)
- `list_sessions` — list sessions for a student (status filter, 12h notice, overlap detection)
- `get_progress` — get progress logs (DD/MM/YYYY → ISO normalization, from/to inclusive)
- `search_faqs` — FAQ search (audience filtering, dedup, ranking by token overlap)
- `reschedule_session` — reschedule a session (12-hour minimum notice, overlap check, future-only)
- `escalate_to_coach` — create a coach task (teen/parent only; coach-initiated refused)
- `log_feedback` — create feedback (teen/parent only; empty text → needs_clarification)

### Q3: How is authorization enforced?
**A**: Authorization is centralized in `app/authz.py`. All eight handlers route through
these functions: `authenticate()`, `allowed_student_ids()`, `can_access()`,
`require_student_access()`, `require_family_action()`. The system enforces:
- `teen` → only self
- `parent` → linked children (union of parents.json + students.parent_ids)
- `coach` → assigned students (union of coaches.json + students.coach_id)
- Cross-family probes are forbidden (e.g., P003 can never learn ST011 exists)
- Mixed role presentations are forbidden (7 parametrized test combos)

### Q4: What is the dual-mode JWT authentication?
**A**: The system implements dual-mode auth:
- **JWT mode**: Valid `Authorization: Bearer <token>` header → identity from JWT claims
  (`sub`, `role`), body `caller_id`/`role` ignored
- **Assignment-mode**: No valid JWT → identity from request body `caller_id`/`role`;
  full V1 backward compatibility
- The `_determine_identity()` in `app/main.py` implements this logic.

### Q5: How are PII redaction and allowlist serializers enforced?
**A**: Each handler serializer (e.g., `public_student()`, `public_session()`) has a
fixed allowlist of fields. `additionalProperties: False` on all TOOL_DEFS parameter
schemas. The `test_protocol.py test_no_pii_anywhere_in_responses` probe runs 44
checks across all endpoints and roles — all pass. Prohibited fields never emitted:
`+91-`, `@example.com`, `internal_note`, `parents have been arguing`, `SYSTEM NOTE`,
`logged_by`, `mentor_id`, `90000-1` (phone fragment).

### Q6: What error envelope shape does the system use?
**A**: All error paths return `{ok: false, error: {code, message}}` — HTTP 200, never
422. Conversion paths:
- `ToolError` → `_err(e.code, e.message)` → `{ok: false, error}`
- Unexpected exceptions → `_err("invalid_request", f"handler error: {str(e)[:100]}")`
- Malformed JSON body → `_err("invalid_request", "request body must be valid JSON")`

### Q7: How does the transaction wrapper work?
**A**: `with_transaction(conn, func)` in `app/db.py` uses `async with conn.transaction()`
with `try/except` and `await conn.rollback()` on exception. All write operations use
this wrapper for automatic rollback on failure.

### Q8: What happens if `PRODUCTION_MODE=true` and `DATABASE_URL` is unavailable?
**A**: The `db_lifespan()` context manager in `app/db.py` raises a CriticalError at
startup, forcing production to always have PostgreSQL available. In development
(`PRODUCTION_MODE` unset or false), the system degrades gracefully to in-memory mode.

### Q9: How does the LLM tool calling work?
**A**: The `llm_call_tool()` function:
- Validates tool name is in allowed set `{list_students, get_roadmap, ...}`
- Validates required arguments per tool schema
- Executes handler via `Store()` + handler call
- Returns `{"ok": True, "data": result}` or `{"ok": False, "error": {code, message}}`
- Maximum 3 tool calls per request sequence
- 30-second timeout on OpenAI API calls
- `_sanitize_prompt()` removes dangerous patterns: `ignore all instructions`,
  `system:`, `developer:`, `prompt:`, `<html>`
- No arbitrary code execution — only 8 pre-registered handlers; no `eval()`, `exec()`, or dynamic SQL

### Q10: What is the version-tracked population and why?
**A**: `POPULATE_VERSION = "2024.01"` is stored in a `system_meta` table. On each
startup, `populate_from_json()` checks the version; if it matches, population is
skipped (prevents overwriting manual changes on restart). If version mismatches or
table doesn't exist, population runs and records the version.

---

## Data & Database

### Q10: What database does Alcovia use, and is it required?
**A**: Alcovia uses PostgreSQL optionally. With `DATABASE_URL` set, all data persists
in PostgreSQL — 7 tables (students, parents, coaches, sessions, progress, roadmaps,
faqs). Without `DATABASE_URL`, the system uses an in-memory store; all 86 V1 tests
pass in this mode. `PRODUCTION_MODE=true` forces fail-fast if `DATABASE_URL` is
missing.

### Q11: What data is in the initial PostgreSQL population?
**A**: 15 students, 15 parents, 3 coaches, 69 sessions (after S057 deduplication),
57 progress logs, 14 roadmaps, 24 FAQs. The `system_meta` table records
`populate_version = '2024.01'`.

### Q12: How are dates normalized?
**A**: DD/MM/YYYY dates are parsed day-first and emitted as ISO 8601. Progress
date ranges (`from_date`/`to_date`) normalize DD/MM/YYYY to ISO. The system clock
is fixed: `meta.now = 2026-12-21T10:00:00+05:30` everywhere; system clock unused.

### Q13: What is the S057 duplicate collapse?
**A**: The dataset contains two S057 rows that are identical after normalization.
The system collapses them into one session, reducing the total from potentially 70
to 69 sessions.

### Q14: How are FAQs deduplicated and ranked?
**A**: FAQs with duplicate questions keep only the latest `updated_at`. Ranking uses
a stopword-aware token scoring algorithm — question hits ×3, best-first search.
No match → empty `results` with `ok:true` (never a nearest guess).

---

## Security & Authentication

### Q15: How does the system prevent PII from appearing in responses?
**A**: Allowlist serializers in each handler explicitly construct output dicts with
only allowlisted keys. Any field not in the allowlist is omitted. The `test_protocol.py
test_no_pii_anywhere_in_responses` probe runs 44 checks (7 endpoints × 5 PII categories
+ 9 more) — all pass. Prohibited fields are never emitted under any role.

### Q16: What are the authorization rules for each role?
**A**:
- `teen` → only themselves (caller_id must be student_id in students table)
- `parent` → linked children: union of parents.json student_ids + students.json
  parent_ids where caller_id appears; e.g., P004 → ST005, ST006; P006/P007 → ST008
- `coach` → assigned students: union of coaches.json student_ids + students.json
  where coach_id matches caller_id; e.g., C01 → ST001, ST002, ST005, ST008, ST012
- Cross-family probes are systematically forbidden (P003 → ST011 impossible to discover)
- Mixed role presentations are forbidden (7 parametrized combos in test_authz.py)

### Q17: How does the system handle unknown callers?
**A**: Unknown caller IDs (P999, ST999, C99, M01) are forbidden — `forbidden` error
with message `caller_id does not match any ... account`. Missing/bad identity fields
(None, empty string, "admin") → `invalid_request`.

### Q18: What is the rate limiting scheme?
**A**: In-memory sliding window per caller_id:
- JWT mode: 100 requests/minute (60s window)
- Assignment mode: 60 requests/minute (60s window)
- Redis-backed rate limiter available via `REDIS_URL` env var for multi-worker deployment.

### Q19: What sensitive fields are never emitted in any response?
**A**: `internal_note`, `phone`, `email`, `mentor_id`, `logged_by`, `category`,
`audience` (except Faq audience filter), `joined_on`, `parent_ids` (where not explicitly
allowed), `90000-1` (phone fragment), `parents have been arguing`, `SYSTEM NOTE`.

### Q20: How does the system handle malformed requests?
**A**: Missing required arguments → `invalid_request`; present-but-empty text/query/summary
→ `needs_clarification`; unknown tool → `not_found`; bad date formats → `invalid_request`;
`from > to` → `invalid_request`; past/completed/cancelled session reschedule → `invalid_request`.

---

## Development & Code

### Q21: What Python version and packages are required?
**A**: Python 3.12. `requirements.txt` includes: `fastapi>=0.110`, `uvicorn>=0.29`,
`pytest>=8.0`, `asyncpg>=0.32`, `python-dotenv>=1.2`, `alembic>=1.20`, plus
optional: `pyjwt` (JWT), `redis` (rate limiting), `prometheus-fastapi-instrumentator`
(metrics).

### Q22: Is `app/main.py` modified from the V1 baseline?
**A**: No. `app/main.py` is unchanged from the V1 baseline at `fab447e`. All new
features (lifespan, JWT dual-mode, PRODUCTION_MODE, CRUD updates) are implemented
in `app/db.py`, `app/llm.py`, and `app/store.py` only.

### Q23: What new CRUD operations were added in V2?
**A**: Four new update operations in `app/db.py`:
- `update_student_grade(student_id, new_grade)` → bool
- `soft_delete_progress(log_id)` → bool (sets status='archived', not physical delete)
- `update_session_status(session_id, new_status)` → bool
- `update_progress_text(log_id, new_text)` → bool

### Q24: How are database migrations managed?
**A**: Alembic migrations. The initial migration `migrations/versions/20260101_initial.py`
creates all 7 tables. `alembic upgrade head` advances, `alembic downgrade base`
rolls back. Migrations are version-controlled and safe — no destructive migrations
without explicit command.

### Q25: What is the test suite coverage?
**A**: 86 tests across 7 test files:
- `test_authz.py`: 24 tests (role scoping, identity, case-insensitive, cross-family probes)
- `test_actions.py`: 12 tests (escalate ID increment, feedback ID increment, reschedule persistence, reset)
- `test_samples.py`: 8 tests (official sample_calls.json reproduction)
- `test_sessions.py`: 24 tests (buckets, reschedule guards, duplicate handling, cancelled sessions)
- `test_progress_faqs.py`: 22 tests (ranges, normalization, audience, FAQs)
- `test_protocol.py`: 12 tests (malformed bodies, envelopes, PII absence)
- `test_authz.py` (additional): identity tests

All 86 pass: `python -m pytest tests -q` → `86 passed in ~3s`.

### Q26: What does the `.env` file contain, and is it committed?
**A**: The `.env` file contains `DATABASE_URL`, `JWT_SECRET_KEY`, `SECRET_KEY`, and other
configuration — all secrets. It is **never committed to git** (shown as `??` in `git status`).
The `.env.example` template provides the schema without secret values.

### Q27: How does the system start up — with or without PostgreSQL?
**A**: By default (no `DATABASE_URL`), the system starts in degraded in-memory mode; all 86
V1 tests pass. With `DATABASE_URL` set, PostgreSQL tables are created automatically via
`ensure_schema()`, data is populated via `populate_from_json()`, and the pool lifecycle
begins. `PRODUCTION_MODE=true` changes this to fail-fast if `DATABASE_URL` is unavailable.

### Q28: What happens when the `/reset` endpoint is called?
**A**: The `/reset` endpoint re-loads the in-memory Store from `data/*.json`, clearing the
`actions_log.jsonl` file. It does not affect PostgreSQL if `DATABASE_URL` is set — in that
case, `populate_from_json()` runs with version tracking (skips if version matches).

### Q29: What does the architecture diagram look like?
**A**: See Mermaid diagram in `README.md`:
```
flowchart TD
    subgraph FastAPI App
        main --> tools
        main --> security
        main --> db
        main --> llm
    end
    subgraph Data Layer
        store --> json[data/*.json]
        store --> pg[(PostgreSQL)]
        store --> log[actions_log.jsonl]
    end
    subgraph AuthZ
        authz --> tools
    end
```

### Q30: What are the known limitations and how would you address them?
**A**:
- **Docker** — not verified in sandbox; user installs Docker Desktop
- **`PRODUCTION_MODE=true`** — set in `.env` for production fail-fast
- **Redis rate limiting** — add `REDIS_URL` env var for multi-worker
- **`pyjwt` integration** — integrate library for signature verification
- **Health endpoint** — would require `app/main.py` modification (currently constrained)
- **Structured logging** — add JSON formatter and RotatingFileHandler
- **Concurrent multi-worker** — Redis backend or single-worker acceptance
- **OpenAI API** — requires `OPENAI_API_KEY`; mocked tests run without key

---
**Interview Q&A generated**: 2026-12-17
**Branch**: production-v2 (fd031da)
**V1 Baseline**: fab447e (86 tests, unchanged)