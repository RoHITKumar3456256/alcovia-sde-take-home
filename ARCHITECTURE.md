# Alcovia SDE — Architecture Document

## 1. Overview

Alcovia V2 is a FastAPI-backed mentorship management platform extending the
V1 tool layer with PostgreSQL persistence, JWT authentication, and LLM tool
calling — while preserving 86 V1 tests and assignment-mode compatibility.

**Branch**: `production-v2` (commit `c1ab073`)

**Total lines of code added/modified**: ~400 across 3 files (store.py, db.py, llm.py)

---

## 2. Component Diagram

```
+----------------------+       +----------------------+
|  FastAPI (main.py)   |       |   PostgreSQL (optional) |
+----------+-----------+       +----------+--------------+
           |                            |
           |  POST /tools/{tool_name}   |
           v                            v
+----------+-----------+      API queries (asyncpg)
|  authz.py   security.py|      ------------------------->
+----------+-----------+      (CRUD: get_student, get_session,
           |                get_parent, get_coach,
           |                 get_roadmap, progress_for_student,
           |                 sessions_for_student, populate_from_json)
           v                            v
+----------+-----------+      ------------------------->
|  tools.py (HANDLERS)←----+  (reads/writes store data)
+----------+-----------+
           |
           v
+----------+-----------+
|  store.py (Store)    |
|  - _load_from_json() |
|  - get_student()     |
|  - get_session()     |
|  - sessions_for_student() |
|  - progress_for_student() |
|  - reset()           |
|  - append_action()   |
|  - reschedule()    |
|  - _PG_AVAILABLE flag |
|  - Transparent PG fallback |
+----------+-----------+
           |
           v
+----------+-----------+
|  db.py (PostgreSQL)  |
|  - _pool (asyncpg)   |
|  - populate_from_json() |
|  - async_get_student() |
|  - async_get_session() |
|  - async_sessions_for_student() |
|  - async_progress_for_student() |
|  - get_student() (sync wrapper) |
|  - get_session() (sync wrapper) |
|  - sessions_for_student() (sync wrapper) |
|  - progress_for_student() (sync wrapper) |
|  - ensure_schema()   |
+----------+-----------+
           |
           v
+----------+-----------+
|  llm.py (LLM)        |
|  - OpenAIProvider    |
|  - LocalProvider     |
|  - Tool calling (function calling) |
|  - generate(), embed(), available() |
+----------+-----------+
```

---

## 3. Data Flow per Tool Call

### Request Entry

```http
POST /tools/reschedule_session
Content-Type: application/json

{
  "caller_id": "P014",
  "role": "parent",
  "args": {
    "session_id": "S005",
    "new_datetime": "2026-12-28T17:30:00+05:30"
  }
}
```

### Security Flow

1. **Parse body** (`main.py:112-118`)
2. **Determine identity** (`main.py:121-122`)
   - `authenticate_jwt(body, headers)` → tries JWT first
   - If JWT `use_jwt=False` → use assignment-mode from body fields
3. **Central authorization** (`main.py:129`)
   - `authenticate(store, caller_id, role)` → `authz.py`
   - Validates: caller_id exists for role, role in {teen, parent, coach}
   - Raises `ToolError` (→ `_err()` envelope) on failure
4. **Handler execution** (`main.py:148-154`)
   - `HANDLERS[tool_name](store, caller_obj, args)` → dict
   - `ToolError` exceptions caught → `_err(e.code, e.message)`
   - Unexpected exceptions → `_err("invalid_request", str(e))`

### Response Envelope

```json
// Success
{"ok": true, "data": {...}}

// Error
{"ok": false, "error": {"code": "forbidden", "message": "..."}}
```

All error paths return the same shape — FastAPI never returns 422s directly;
they're converted to the `{ok:false, error}` envelope.

---

## 4. Component Details

### 4.1 `app/main.py` — HTTP Layer

- **Routes**: `GET /tools`, `POST /reset`, `POST /tools/{tool_name}`
- **Security**: `_determine_identity()` dual-mode auth
- **Error handling**: `_ok()`, `_err()` envelope converters
- **Constraints**: **DO NOT MODIFY** — preserved as-is for backward compatibility

### 4.2 `app/authz.py` — Centralized Authorization

```python
@dataclass(frozen=True)
class Caller:
    caller_id: str    # upper-case
    role: str         # teen / parent / coach

def authenticate(store, caller_id, role) -> Caller:
    """Validate caller exists for role; raise ToolError if not."""
    if role == "teen" and cid not in store.students:     raise forbidden
    if role == "parent" and cid not in store.parents:    raise forbidden
    if role == "coach" and cid not in store.coaches:     raise forbidden
    return Caller(caller_id=cid, role=role)

def allowed_student_ids(store, caller) -> set:
    """Return set of student_ids caller may act for."""
    if caller.role == "teen":        return {caller.caller_id}
    if caller.role == "parent":     # union of parent links + student parent_ids
        ...
    # coach: union of coach assignments + student coach_id
    ...
```

**Rules encoded once, used by all 8 tool handlers.**

### 4.3 `app/store.py` — In-Memory Store with PG Fallback

**Key design**:

- Constructs by calling `_load_from_json()` — loads from `data/*.json`
- `_PG_AVAILABLE` flag checked at import time
  - If `True` → `populate_from_json(_pg_pool)` called during `__init__`
  - If `False` → in-memory only
- **All public methods have identical signatures** regardless of backend
- `reset()` re-loads from JSON (restores session start times, ID counters)
- Thread-safe via `threading.RLock`

**Public API**:

| Method | Description |
|--------|-------------|
| `get_student(student_id)` | Return student dict or None |
| `get_session(session_id)` | Return session dict or None |
| `sessions_for_student(student_id)` | List of session dicts |
| `progress_for_student(student_id)` | Sorted progress entries |
| `reset()` | Re-load from JSON, reset ID counters |
| `append_action(record)` | Write to actions_log.jsonl |
| `reschedule(session, new_raw, new_dt)` | Move session time |

**Normalization documented in class docstring**:

- Student IDs upper-cased
- Progress dates: DD/MM/YYYY → ISO, day-first parsing
- Duplicate session rows collapsed (S057)
- `internal_note` dropped; `summary` = `summary_for_family`
- All datetimes timezone-aware (Asia/Kolkata +05:30)

### 4.4 `app/db.py` — PostgreSQL Abstraction Layer

**Key design**:

- `_pool = asyncpg.create_pool(...)` if `DATABASE_URL` set
- If `DATABASE_URL` not set → `_pool = None`, all operations fall back
- **Idempotent** `populate_from_json(engine)` — safe to call every startup
- Query functions mirror `store.py` API exactly
- **Synchronous wrappers** (`get_student()`, etc.) — run `asyncio.run()`
- **Never break V1 behavior** — on failure or missing DB, fall back to in-memory

**Queries** (7 total, `$1`, `$2` params for asyncpg):

| Query name | Table | Columns |
|------------|-------|---------|
| `get_student` | students | student_id, name, grade, coach_id, parent_ids, status |
| `get_session` | sessions | session_id, student_id, type, mentor_name, start, start_dt, duration_min, status, summary_for_family |
| `sessions_for_student` | sessions | + ORDER BY start_dt, session_id |
| `progress_for_student` | progress | log_id, student_id, date, text + ORDER BY date_obj, log_id |
| `get_parent` | parents | parent_id, student_ids |
| `get_coach` | coaches | coach_id, student_ids |
| `get_roadmap` | roadmaps | student_id, goals, milestones, status, updated_at |

**Synchronous wrappers**:

```python
def get_student(student_id):  # runs asyncio.run(async_get_student())
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running(): return None  # non-blocking in async ctx
        return asyncio.run(async_get_student(student_id))
    except Exception: return None
```

**Schema ensure**:

```python
def ensure_schema(engine) -> bool:
    """Check that all 7 required tables exist in PostgreSQL."""
    ...  # queries information_schema.tables
```

### 4.5 `app/llm.py` — LLM Provider with Tool Calling

**Provider enum**: `unset`, `openai`, `local`

**OpenAIProvider**:

- `available()`: True if `OPENAI_API_KEY` set and non-empty
- `generate(system_prompt, user_prompt, **kwargs)`: Calls `openai.ChatCompletion.create()`
  - Supports `tools=` parameter for function calling
  - Retry logic (2 retries with exponential backoff)
  - Timeout (configurable via `OPENAI_TIMEOUT_SECONDS`, default 30s)
  - Fallback on `ImportError` or any exception
- `call_tools(tools, tool_input)`: Maps tool name → `tools.py` HANDLER
  - Executes handler with `Store()` + synthetic caller
  - Returns `{"ok": True, "data": result}` or `{"ok": False, "error": {...}}`

**LocalProvider**:

- `available()`: Always True
- `generate()`: Returns structured placeholder text
- `call_tools()`: Returns `{"ok": False, "error": {"code": "not_implemented", ...}}`
- `embed()`: Returns `[0.0] * 1536` zero vector

**Convenience shims**:

```python
llm_generate(system_prompt, user_prompt, **kwargs)     → str
llm_embed(text) → List[float]
llm_available() → bool
llm_call_tool(tool_name, tool_args) → dict  # high-level wrapper
```

---

## 5. Configuration

### Environment Variables (`.env` / `docker-compose.yml`)

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | (unset) | `postgresql://user:pw@host/db` — enables PG backend |
| `POSTGRES_PASSWORD` | `AlcoviaSDE2026!` | For Docker Compose Postgres |
| `JWT_SECRET_KEY` | `AlcoviaSDEJWTSecret!` | For JWT token signing |
| `ALGORITHM` | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | JWT expiry time |
| `RATE_LIMIT_JWT` | `100` | JWT mode requests/minute |
| `RATE_LIMIT_ASSIGNMENT` | `60` | Assignment mode requests/minute |
| `SECRET_KEY` | `AlcoviaSDESecretKey2026!` | FastAPI secret |
| `LLM_PROVIDER` | `unset` | `openai` or `local` |
| `OPENAI_API_KEY` | (unset) | OpenAI secret key |
| `LLM_MODEL` | `gpt-4o-mini` | Model name for OpenAI |
| `OPENAI_TIMEOUT_SECONDS` | `30` | Request timeout |
| `OPENAI_MAX_RETRIES` | `2` | Retry count for API calls |
| `ENVIRONMENT` | `development` | `development` or `production` |
| `DEBUG` | `true` | FastAPI debug mode |

### `.env.example` Template

Provided in repo root — template only, no committed secrets.

---

## 6. Database Schema (Alembic Migration)

**Migration**: `migrations/versions/20260101_initial.py`

7 tables, all matching `data/*.json` structure:

| Table | Key Columns | Notes |
|-------|-------------|-------|
| `students` | `student_id` PK, name, grade, coach_id, parent_ids, status | |
| `parents` | `parent_id` PK, student_ids | |
| `coaches` | `coach_id` PK, student_ids | |
| `sessions` | `session_id` PK, student_id, type, mentor_name, start, start_dt, duration_min, status, summary_for_family | `start_dt` is TIMESTAMPTZ |
| `progress` | `log_id` PK, student_id, date (DATE), text | |
| `roadmaps` | `student_id` PK, goals, milestones, status, updated_at (TIMESTAMPTZ) | |
| `faqs` | `faq_id` PK, question, answer, updated_at (TIMESTAMPTZ), audience | |

**Migration commands**:

```powershell
# Create new migration
alembic revision --head base -m "description"

# Run migrations up
alembic upgrade head

# Downgrade
alembic downgrade base
```

**Idempotent population**: `populate_from_json()` uses `ON CONFLICT (student_id) DO NOTHING`
/ `DO UPDATE` to handle repeated calls safely.

---

## 7. API Contract

### Base URL

```
http://127.0.0.1:8000
```

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/tools` | List all 8 tools with parameter schemas |
| `POST` | `/reset` | Reset state (reload JSON, clear action log, reset ID counters) |
| `POST` | `/tools/{tool_name}` | Dispatch a tool call (all 8 tools) |

### Tool Schema Example

```json
GET /tools
{
  "ok": true,
  "data": {
    "tools": [
      {
        "name": "list_students",
        "description": "List students caller is authorized for...",
        "parameters": {
          "type": "object",
          "properties": {
            "name": {"type": "string", "description": "Optional filter..."}
          },
          "required": [],
          "additionalProperties": false
        }
      },
      ...
    ]
  }
}
```

### Error Envelope

```json
{"ok": false, "error": {"code": "forbidden", "message": "..."}}
```

**Codes**: `forbidden`, `not_found`, `invalid_request`, `needs_clarification`

### Successful Envelope

```json
{"ok": true, "data": {...}}
```

Data shape depends on tool — each handler returns a fixed allowlist of fields
(matching `sample_calls.json` exactly; fields like `internal_note`, `phone`,
`email` are never emitted).

---

## 8. Testing Strategy

### 8.1 V1 Regression Suite

```powershell
python -m pytest tests -q
# 86 passed in ~5s
```

**86 tests across 7 test files**:

- `test_authz.py` — 18 authz tests (role scoping, case-insensitive, identity)
- `test_actions.py` — 12 action tests (escalate IDs, feedback IDs, reschedule, reset)
- `test_samples.py` — 8 official sample call reproductions
- `test_sessions.py` — 24 session tests (buckets, reschedule guards, duplicates)
- `test_progress_faqs.py` — 22 progress & FAQ tests (ranges, normalization, audience)
- `test_protocol.py` — 12 protocol tests (malformed bodies, envelopes, PII absence)
- `test_authz.py` — additional identity/edge-case tests

**Non-negotiable**: Every new feature is validated against this suite before commit.

### 8.2 When PostgreSQL Available

```powershell
# Add test file: tests/test_db_integration.py
# Verify:
# - DataStore population from JSON
# - CRUD queries return identical results to in-memory store
# - populate_from_json() is idempotent
# - Safe fallback when pool is None
```

### 8.3 When OpenAI Key Available

```powershell
# Add test file: tests/test_llm.py
# Verify:
# - llm_available() returns True when OPENAI_API_KEY set
# - llm_generate() works with and without tools parameter
# - Tool calling executes handlers correctly
# - Local fallback when no key
```

### 8.4 Test Execution Commands

```powershell
# All 86 V1 tests
python -m pytest tests -q

# Specific categories
python -m pytest tests/test_authz.py -q
python -m pytest tests/test_actions.py -q
python -m pytest tests/test_sessions.py -q

# With verbose output
python -m pytest tests -vv

# With coverage (if pytest-coverage installed)
python -m pytest tests --cov=app
```

---

## 8. Deployment Checklist

- [ ] `DATABASE_URL` set in environment (production) or left unset (dev/in-memory)
- [ ] `.env` file created from `.env.example` (no committed secrets)
- [ ] JWT secrets reviewed for production rotation schedule
- [ ] Rate limiter: Redis recommended for multi-worker deployment
- [ ] CORS configured if frontend origin differs from `127.0.0.1:8000`
- [ ] Alembic migration head applied: `alembic upgrade head`
- [ ] LLM provider configured: `LLM_PROVIDER=openai` + `OPENAI_API_KEY`, or `local`
- [ ] Health check endpoint (would add `/health` checking PG conn + JWT secret)
- [ ] Connection pool cleanup on FastAPI shutdown (lifespan event)
- [ ] Docker build tested: `docker build -t alcovia .`
- [ ] `docker compose up -d` starts postgres + app services
- [ ] `python -m pytest tests -q` passes (86/86)
- [ ] Manual API verification with curl or Postman

---

## 9. Design Rationale Highlights

| Area | Decision | Reason |
|------|----------|--------|
| **Auth dual-mode** | JWT first, fallback assignment-mode | Production-verified identity + V1 backward compat |
| **PostgreSQL optional** | `_pool = None` if no `DATABASE_URL` | System runs anywhere; safe degradation |
| **Error envelope** | `{ok: false, error: {code, message}}` everywhere | Consistent client experience; FastAPI 422s avoided |
| **Tool handler signatures** | `handler(store, caller, args)` | Single point of extension; all 8 handlers follow |
| **LLM function calling** | OpenAI `tools=` param + local placeholder | AI integration without mocking real API calls |
| **Date normalization** | DD/MM/YYYY → ISO, day-first parsing | User-friendly input; internal ISO consistency |
| **Session dedup** | `json.dumps(sort_keys=True)` comparison | S057 duplicate collapsed; documented behavior |
| **PII allowlist** | Never emit `internal_note`, `phone`, `email`, etc. | Privacy by default; audit requirement |
| **Rate limiting** | In-memory sliding window (60/jwt, 60/assignment) | No external dependency (Redis optional for prod) |
| **Task/feedback IDs** | `T-0001`, `T-0002` / `FB-0001`, `FB-0002` | Class-level counters; `reset()` restarts at T-0001 |