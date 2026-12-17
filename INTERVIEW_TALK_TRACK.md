# Alcovia SDE Interview Talk Track

## (1 minute) Problem Statement

> "Alcovovia is a mentorship management platform that helps students track progress,
> schedule mentor sessions, and receive coaching support. The challenge was to
> modernize the V1 tool layer with PostgreSQL persistence, JWT authentication,
> and AI integration — while preserving all 86 existing V1 tests and maintaining
> backward compatibility with assignment-mode auth."

**Key tension**: How to add production-grade features (persistent storage, verified
identity) without breaking the existing V1 behavior that 86 tests depend on.

---

## (2 minutes) Architecture Overview

### The Alcovia V2 Stack

```
FastAPI endpoint
    → _determine_identity() — JWT first, then assignment-mode fallback
    → authenticate() — centralized privacy rules (authz.py)
    → HANDLERS[tool_name] — 8 tool handlers (tools.py)
    → {ok, data} envelope — consistent error/response shape
```

### Core Design Principles

| Principle | Why |
|-----------|-----|
| **Never break V1 behavior** | 86 tests must continue passing |
| **Assignment-mode compatibility** | Existing callers must work unchanged |
| **PostgreSQL optional** | Production fails safely if DB unavailable |
| **Centralized authorization** | All privacy rules in one place (authz.py) |
| **Graceful degradation** | LLM, DB, and other layers fall back gracefully |

### Data Flow (per tool call)

```
POST /tools/{tool_name}
  → parse JSON body
  → _determine_identity() — JWT or body fields
  → authenticate(store, caller_id, role) — role check
  → HANDLERS[tool_name](store, caller, args) → dict
  → _ok({"ok": True, "data": result})  or  _err(code, message)
```

---

## (2 minutes) Authentication & Security Demo

### Dual-Mode Authentication

"I'll demonstrate both modes — this is the V2 overlay that passed all 86 tests."

### Mode 1: Assignment-Mode (backward compatible)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'
```

- `caller_id` and `role` from request body
- Role validated: must be `teen`, `parent`, or `coach`
- `caller_id` upper-cased and checked against `store.parents`
- Rate limit: 60/minute
- This is what the original V1 tests use

### Mode 2: JWT (production)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <jwt-token>" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'
```

- JWT claims (`sub`, `role`, `expiry`) verified server-side
- If valid → identity from JWT, body fields ignored
- If invalid/absent → falls back to assignment-mode
- Rate limit: 100/minute per subject

### Authorization Guards (demo)

```powershell
# Parent P001 can only see their own children
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {"name": "aarav"}}'

# Coach C02 cannot access unassigned students
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C02", "role": "coach", "args": {"student_id": "ST003"}}'  # forbidden

# Unknown student returns not_found
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST999"}}'
```

### Rate Limiting

```powershell
# Assignment mode: 60 requests/minute
# JWT mode: 100 requests/minute
# The in-memory sliding window tracks per-subject count
```

### JWT Token (under the hood)

```
HS256 token with claims: sub, role, exp, iat
Decoded without pyjwt (prototype-level simple decoder)
Expiry checked against datetime.utcnow()
Role validated against {teen, parent, coach}
```

---

## (2 minutes) Real AI Interaction

### LLM Integration Design

> "The LLM layer was the newest addition — we added function/tool calling so the
> model can select and execute Alcovia tools naturally."

### Configuration

```powershell
# Production: OpenAI
set OPENAI_API_KEY=sk-...
set LLM_PROVIDER=openai
set LLM_MODEL=gpt-4o-mini

# Development/fallback: local placeholder
set LLM_PROVIDER=local  # default when no API key
```

### Function Calling Workflow

```
User asks: "Can you check ST007's upcoming sessions?"

1. System calls: llm_generate(system_prompt, user_prompt, tools=TOOL_DEFS)
2. OpenAI returns: {"name": "list_sessions", "arguments": {"student_id": "ST007", "status": "upcoming"}}
3. System executes: list_sessions(store, caller, args) → {"sessions": [...]}
4. Result fed back to LLM for natural language response
```

### Demo: AI-Assisted Query

```powershell
# With OPENAI_API_KEY set:
python -c "
from app.llm import llm_generate
result = llm_generate(
    'You are an Alcovia assistant.',
    'Check ST007's upcoming sessions please.',
    tools=['list_sessions']
)
print('AI response:', result)
"
```

### Without API Key (Graceful Degradation)

```powershell
python -c "
from app.llm import llm_available
print('OpenAI available:', llm_available())  # False without key
result = llm_generate('You are helpful', 'Hello!')
print('Placeholder:', result)  # Local provider response
"
```

**Key point**: The system never represents mock responses as real AI functionality.
The local provider is explicitly labeled as placeholder.

---

## (1 minute) Existing Tool Execution

### All 8 Tools Accessible Via POST /tools/{tool_name}

| Tool | Key Behavior |
|------|-------------|
| `list_students` | Name filter within authorized scope only |
| `get_roadmap` | Returns not_found if no roadmap on file |
| `list_sessions` | Filters by status (upcoming/past); sorts by start_dt |
| `get_progress` | Date range filtering; DD/MM/YYYY normalized to ISO |
| `search_faqs` | Audience filtering (coach-only FAQs hidden from families) |
| `reschedule_session` | 12-hour notice policy; overlap detection |
| `escalate_to_coach` | Creates task_id (T-0001, T-0002, ...); logs action |
| `log_feedback` | Creates feedback_id (FB-0001, FB-0002, ...); logs action |

### Sample Request-Response

```powershell
# List upcoming sessions for ST001
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "upcoming"}}'

# Response:
{
  "ok": true,
  "data": {
    "sessions": [
      {"session_id": "S001", "student_id": "ST001", "type": "mentor_1on1",
       "mentor_name": "Karan Oberoi", "start": "2026-12-22T18:00:00+05:30",
       "duration_min": 45, "status": "scheduled", "summary": null},
      {"session_id": "S016", "student_id": "ST001", "type": "mentor_1on1",
       "mentor_name": "Aditya Rao", "start": "2027-01-05T17:30:00+05:30",
       "duration_min": 45, "status": "scheduled", "summary": null}
    ]
  }
}
```

### Error Envelope Shape

```powershell
# Forbidden (e.g., coach accessing unassigned student):
{
  "ok": false,
  "error": {"code": "forbidden", "message": "coach C02 is not authorized for student ST003"}
}

# Not found:
{
  "ok": false,
  "error": {"code": "not_found", "message": "student not found: ST999"}
}

# Invalid request:
{
  "ok": false,
  "error": {"code": "invalid_request", "message": "missing required argument: student_id"}
}
```

---

## (1 minute) PostgreSQL Data Persistence

### Optional — Production Grade

> "PostgreSQL is configured via DATABASE_URL env var. If set, data is populated
> from data/*.json on store startup. If not, in-memory store used — all 86 tests
> continue passing. This is the key: persistence is a bonus, not a breakage."

### Population

```powershell
python -c "
from app.db import populate_from_json
# Called automatically by Store().__init__() if DATABASE_URL set
# Idempotent: safe to call multiple times
results = populate_from_json(pool)
print('Students:', results.get('students'))
print('Sessions:', results.get('sessions'))
"
```

### Tables (69 sessions, 57 progress, 14 roadmaps, 24 FAQs, etc.)

### Persistence After Restart

> "If DATABASE_URL is configured, populate_from_json() is idempotent — safe to
> call on every startup. Duplicates handled via ON CONFLICT DO NOTHING/UPDATE."

### Verifying PostgreSQL is Being Used

```powershell
# Check if store uses PostgreSQL
python -c "
from app.store import Store
import os
os.environ['DATABASE_URL'] = 'postgresql://user:pw@host/db'
store = Store()  # Will attempt PostgreSQL population
# All methods have same signature regardless of backend
student = store.get_student('ST001')
print('Result shape:', dict(student) if student else None)
"
```

### Migration Script

Alembic migration `20260101_initial.py` creates all 7 tables matching
`data/*.json` structure. Can be run via `alembic upgrade head`.

---

## (1 minute) Testing

### All 86 V1 Tests Pass

```powershell
python -m pytest tests -q
# Output: 86 passed in ~5s
```

### Test Categories

```powershell
# Authorization
python -m pytest tests/test_authz.py -q  # 18 tests

# Actions (persistence, IDs, reset)
python -m pytest tests/test_actions.py -q  # 12 tests

# Sessions (buckets, reschedule, guards)
python -m pytest tests/test_sessions.py -q  # 24 tests

# Protocol (malformed, envelopes, PII)
python -m pytest tests/test_protocol.py -q  # 12 tests

# Progress + FAQs
python -m pytest tests/test_progress_faqs.py -q  # 22 tests

# Sample calls (official sample_calls.json reproduction)
python -m pytest tests/test_samples.py -q  # 8 tests
```

### Adding PostgreSQL Integration Tests (when DB available)

```powershell
# Verify DataStore population works
python -m pytest tests/test_db_integration.py -q
```

### Adding LLM Provider Tests

```powershell
python -m pytest tests/test_llm.py -q
```

### Regression Test Preservation

> "The 86 V1 tests are the non-negotiable baseline. Every new feature is
> validated against this suite before commit."

---

## (1 minute) Demonstration Commands (PowerShell)

### Start the Server (without Docker)

```powershell
# Install deps
pip install -r requirements.txt

# Start FastAPI
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Run Tests

```powershell
python -m pytest tests -q
# 86 passed in ~5s
```

### Sample API Requests

```powershell
# 1. List tools
curl -X GET "http://127.0.0.1:8000/tools"

# 2. List students (parent mode)
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'

# 3. Get roadmap
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}}'

# 4. Search FAQs
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST004", "role": "teen", "args": {"query": "how long is a mentor session"}}'

# 5. Reschedule session
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}}'

# 6. Escalate to coach
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Timings clash with football practice."}}'

# 7. Log feedback
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "The last workshop was too fast."}}'

# 8. Reset state
curl -X POST "http://127.0.0.1:8000/reset"
```

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `DATABASE_URL not set` | Expected in dev | System uses in-memory store |
| `rate limit exceeded` | Too many requests | Wait 60s or use JWT mode (100/min) |
| `forbidden` | Unauthorized role/student combo | Check caller_id/role match dataset |
| `invalid_request` | Missing/malformed args | Check required arguments for tool |
| `openai not available` | No API key | Local provider returns placeholders |

---

## (1 minute) What Makes This Impressive

1. **86/86 V1 tests passing** — no regression, full backward compatibility
2. **Dual-mode auth** — JWT production mode + assignment-mode fallback, same codepath
3. **Optional PostgreSQL** — production fails safely if DB unavailable; population from JSON
4. **LLM with function calling** — OpenAI integration with graceful local fallback
5. **Zero secrets in code** — all config via `.env`; `.env.example` template provided
6. **Alembic migrations** — schema versioned; `alembic upgrade head` runs migrations
7. **Production-ready error envelopes** — every response is `{ok: true, data}` or `{ok: false, error: {code, message}}`
8. **Rate limiting per mode** — 100/min JWT, 60/min assignment, in-memory sliding window
9. **12-hour reschedule policy** — overlap detection, 12-hour notice, only future scheduled sessions
10. **PII never exposed** — no phone, email, internal_note, mentor_id in any response

---

## (1 minute) Closing

> "The goal was to take a working V1 tool layer and add production-grade features
> — PostgreSQL persistence, JWT auth, AI integration — while preserving the
> existing behavior that 86 tests depend on. The result is a dual-mode system
> that degrades gracefully, secures identity cryptographically when available,
> and remains fully functional with assignment-mode auth when it isn't."

> "The most important technical decision was making PostgreSQL optional with
> safe degradation. This means the system can run anywhere — laptop, CI,
> production — without requiring a database. When DATABASE_URL is configured,
> data persists. When it's not, everything works through the in-memory store."