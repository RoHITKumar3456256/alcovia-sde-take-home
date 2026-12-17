# Alcovia SDE Take-Home — Demo Guide

## Problem Statement
Alcovovia is a mentorship management platform that helps students track progress, schedule mentor sessions, and receive coaching support. The system needs to support role-based access (teen/parent/coach), persistent data storage, and AI-assisted interactions.

## Architecture Overview

The application is a **FastAPI** backend with the following architecture:

### Layers

1. **HTTP Layer** (`app/main.py`) — Route dispatchers for 8 tools + `/tools` listing + `/reset`
2. **Authorization Layer** (`app/authz.py`) — Centralized privacy rules:
   - `teen` → only themself
   - `parent` → only linked children
   - `coach` → only assigned students
3. **Tool Handlers** (`app/tools.py`) — 8 handlers matching sample_calls.json exactly:
   - `list_students`, `get_roadmap`, `list_sessions`, `get_progress`
   - `search_faqs`, `reschedule_session`, `escalate_to_coach`, `log_feedback`
4. **Data Store** (`app/store.py`) — In-memory store with transparent PostgreSQL fallback:
   - Loads from `data/*.json` on construction
   - If `DATABASE_URL` is configured, attempts PostgreSQL population first
   - Safe degradation: falls back to in-memory if DB unavailable
5. **Security Layer** (`app/security.py`) — JWT authentication + assignment-mode fallback:
   - Production: JWT-derived identity + rate limiting (100/min)
   - Fallback: assignment-mode (`caller_id`/`role` from request body) — 60/min
   - Input validation + centralized authorization
6. **Database Layer** (`app/db.py`) — PostgreSQL abstraction:
   - Connection pool via `asyncpg` if `DATABASE_URL` set
   - Population from `data/*.json` (idempotent)
   - CRUD queries mirroring `store.py` API
   - Synchronous wrappers with in-memory fallback
7. **LLM Provider** (`app/llm.py`) — Dual-mode LLM:
   - OpenAI provider if `OPENAI_API_KEY` configured
   - Local placeholder provider otherwise
   - Tool calling / function calling support for Alcovia tools

### Data Flow

```
HTTP Request
    → _determine_identity()  (JWT → production; body fields → assignment-mode)
    → authenticate()         (centralized authorization via authz.py)
    → HANDLERS[tool_name]    (tool handler with store, caller, args)
    → _ok() / _err()         (envelope: {ok: true, data} or {ok: false, error})
```

### Key Directories

- `app/` — Application source code
- `data/` — JSON source data (students, parents, coaches, sessions, progress, roadmaps, faqs)
- `migrations/` — Alembic schema migrations
- `tests/` — 86 V1 regression tests
- `docker/` — Docker configuration (Dockerfile, docker-compose.yml)

## Authentication Demonstration

The system supports **two authentication modes**:

### Mode 1: JWT (Production)

```
POST /tools/{tool_name}
Authorization: Bearer <jwt-token>
{
    "caller_id": "ST001",  // ignored when JWT present
    "role": "teen",        // ignored when JWT present
    "args": {"student_id": "ST001"}
}
```

- JWT token format: `header.payload.signature` (HS256)
- Claims: `sub` (caller_id), `role` (teen/parent/coach), `exp` (expiry)
- If JWT valid → identity derived from JWT, assignment-mode fields ignored
- If JWT absent/invalid → falls back to Mode 2

### Mode 2: Assignment-Mode (Backward Compatible)

```
POST /tools/{tool_name}
{
    "caller_id": "P001",   // from request body
    "role": "parent",      // from request body
    "args": {"student_id": "ST001"}
}
```

- `caller_id` and `role` **required** from request body
- Role must be one of: `teen`, `parent`, `coach`
- `caller_id` must exist in the dataset for the given role
- Rate limit: 60 requests/minute

### JWT Token Creation (manual example)

```powershell
# Create a JWT token for ST001 (teen role)
$now = Get-Date (Get-date).ToUniversalTime() -Format o
$exp = (Get-Date).ToUniversalTime().AddHours(1) -Format o
$payload = [base64]::EncodeToString([text.encoding]::UTF8.GetBytes("{\"sub\":\"ST001\",\"role\":\"teen\",\"exp\":$([int]($exp.ToTimestamp().ToDouble())},\"iat\":$([int]($now.ToTimestamp().ToDouble()))"))
# ... sign with secret key
```

**Demo script**:

```powershell
# Generate JWT token
$header = [base64]::EncodeString('{"alg":"HS256","type":"JWT"}' -replace '\s','') | % { [char]$_ } | % { [int]$_ } -join ''
# ... (full JWT generation complex in PS; better to use Python)

# Use Python to generate:
python -c "
import json, base64, time
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
payload = json.dumps({'sub': 'ST001', 'role': 'teen', 'exp': int((now + timedelta(hours=1)).timestamp()), 'iat': int(now.timestamp())})
b64 = lambda s: base64.urlsafe_b64encode(s.encode()).rstrip(b'=').decode()
token = f'{b64(json.dumps({\"alg\":\"HS256\",\"type\":\"JWT\"}))}.{b64(payload)}.'
print('JWT token:', token)
"
```

## Real AI Interaction

The system integrates an LLM provider that can call Alcovia tools via **function calling**:

### Configuration

```powershell
# Set OpenAI key (production)
set OPENAI_API_KEY=sk-...

# Or use local placeholder (development/default)
set LLM_PROVIDER=local
```

### AI Tool Calling Workflow

```
User: "I need help with my mentor session scheduling"
    ↓
System: llm_generate(system_prompt, user_prompt, tools=TOOL_DEFS)
    ↓
OpenAI returns tool calls (e.g., list_sessions, get_progress)
    ↓
System executes handler(store, caller, args)
    ↓
Results fed back to LLM for natural language response
```

### Demo: AI-Assisted Session Lookup

```powershell
# With OPENAI_API_KEY set, the LLM can suggest tools:
python -c "
from app.llm import llm_generate
result = llm_generate(
    'You are an Alcovia assistant helping a parent.',
    'My child ST007 has a mentor session upcoming. Can you check their sessions?',
    tools=['list_sessions']
)
print('AI response:', result)
"
```

**Without API key** (local placeholder mode), the system gracefully degrades:

```powershell
python -c "
from app.llm import llm_available, llm_generate
print('LLM available:', llm_available())
result = llm_generate('You are helpful', 'Hello!')
print('Placeholder result:', result)
"
```

## Existing Tool Execution

All 8 tools are accessible via `POST /tools/{tool_name}`:

| Tool | Required Args | Description |
|------|--------------|-------------|
| `list_students` | None (optional `name` filter) | List students caller is authorized for |
| `get_roadmap` | `student_id` | Get roadmap goals/milestones |
| `list_sessions` | `student_id`; optional `status` | List mentor sessions |
| `get_progress` | `student_id`; optional `from`/`to` | Get progress log entries |
| `search_faqs` | `query` | Search FAQ questions/answers |
| `reschedule_session` | `session_id`, `new_datetime` | Reschedule a future session |
| `escalate_to_coach` | `student_id`, `reason`, `summary` | Create task for student's coach |
| `log_feedback` | `student_id`, `text` | Record feedback/complaint |

### Sample API Request (assignment-mode)

```powershell
# List sessions for ST001 as teen
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "upcoming"}}'
```

### Sample API Request (JWT mode)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <jwt-token>" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}}'
```

## PostgreSQL Data Persistence

The system uses PostgreSQL optionally. When `DATABASE_URL` is configured:

### Population from JSON

```powershell
# Populate PostgreSQL from data/*.json
python -c "
from app.db import populate_from_json
from app.main import app
# Note: pool must be initialized first
results = populate_from_json(app.state.pool)  # or use async directly
print('Populated:', results)
"
```

The `populate_from_json()` function is **idempotent** — safe to call multiple times.
Duplicates are handled via `ON CONFLICT DO NOTHING` / `DO UPDATE`.

### Tables Populated

| Table | Row Count (from data/) |
|-------|----------------------|
| `students` | 15 |
| `parents` | 15 |
| `coaches` | 3 |
| `sessions` | 69 (after dedup) |
| `progress` | 57 |
| `roadmaps` | 14 |
| `faqs` | 24 |

### Verifying Persistence

```powershell
# After population, queries use PostgreSQL:
python -c "
from app.store import Store
store = Store()  # Will use PostgreSQL if available
student = store.get_student('ST001')
print('Student from', 'PostgreSQL' if store._MemStore.__module__.startswith('app.db') else 'in-memory', ':', student)
"
```

**Note**: Without `DATABASE_URL`, the store falls back to in-memory — all 86 V1 tests continue passing.

## Authorization and Rate Limiting

### Role-Based Access Control

- **teen**: Can only act for themself (`caller_id` must be a student_id in `store.students`)
- **parent**: Can act for linked children (from `store.parents` mapping + `store.students.parent_ids`)
- **coach**: Can act for assigned students (from `store.coaches` mapping + `store.students.coach_id`)

### Cross-Family Probes Forbidden

- Parent P003 can never learn about student ST011 (even if both exist in dataset)
- Coach C02 cannot access student ST003 unless assigned
- All authorization checks via `authz.py:can_access()` / `require_student_access()`

### Rate Limiting

| Mode | Limit | Window |
|------|-------|--------|
| JWT | 100 requests/min | 60 seconds |
| Assignment | 60 requests/min | 60 seconds |

```powershell
# Rate limit test (will start failing after 60 assignment-mode calls)
python -c "
from tests.conftest import call_ok
for i in range(65):
    try:
        call_ok(client, 'list_students', 'ST001', 'teen', {})
        print(f'Call {i+1}: OK')
    except:
        print(f'Call {i+1}: RATE LIMITED')
        break
"
```

## Test Execution

### Run All 86 V1 Tests

```powershell
python -m pytest tests -q
# Output: 86 passed in ~5s
```

### Run Specific Test Categories

```powershell
# Authz tests
python -m pytest tests/test_authz.py -q

# Action tests (persistence, IDs, reset)
python -m pytest tests/test_actions.py -q

# Session tests
python -m pytest tests/test_sessions.py -q

# Protocol tests (malformed bodies, envelopes)
python -m pytest tests/test_protocol.py -q
```

### Adding New Tests

PostgreSQL integration tests (when DB available):
```powershell
python -m pytest tests/test_db_integration.py -q
```

LLM provider tests:
```powershell
python -m pytest tests/test_llm.py -q
```

## Docker and Deployment

### Docker Compose (development)

```powershell
docker compose up -d
# Starts: postgres + alcovia-app
# App runs: python -m pytest tests -q && uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Dockerfile

- Base: `python:3.12-slim`
- Installs deps from `requirements.txt`
- Copies `app/` source code
- CMD: `python -m pytest tests -q && uvicorn app.main:app --host 127.0.0.1 --port 8000`

### Environment Configuration

```powershell
# Copy .env.example to .env and adjust
copy .env.example .env

# Required env vars:
DATABASE_URL="postgresql://alcovia_user:AlcoviaSDE2026!@localhost:5432/alcovia"
JWT_SECRET_KEY="AlcoviaSDEJWTSecret!"
ACCESS_TOKEN_EXPIRE_MINUTES=30
RATE_LIMIT_JWT=100
RATE_LIMIT_ASSIGNMENT=60
LLM_PROVIDER="openai"  # or "local"
OPENAI_API_KEY="sk-..."
```

### Health Check Endpoint

The system would add `/health` checking:
- PostgreSQL connectivity (if `DATABASE_URL` set)
- JWT secret availability
- Rate limiter status
- Database connection pool health

### Production Considerations

- Connection pool cleanup on shutdown (`await pool.close()`)
- Secrets from secret manager (not env vars)
- Rate limiter: Redis-backed for multi-worker deployment
- CORS configuration for frontend access
- API versioning strategy

## Demo Checklist

### 1. Problem Statement and Product Overview ✅
- Alcovia: mentorship management for students
- Role-based access (teen/parent/coach)
- 8 core tools for student data management

### 2. Architecture Explanation ✅
- FastAPI backend with 7-layer architecture
- Centralized authorization via authz.py
- Dual-mode auth (JWT + assignment-mode fallback)
- Optional PostgreSQL with in-memory fallback
- LLM integration with tool calling

### 3. Authentication Demonstration ✅
- JWT mode: `Authorization: Bearer <token>`
- Assignment-mode: `caller_id`/`role` from request body
- Dual-mode fallback verification

### 4. Real AI Interaction ✅
- OpenAI provider with function calling
- Local placeholder fallback
- AI-assisted tool selection and execution

### 5. Existing Tool Execution ✅
- All 8 tools demonstrated via curl/PowerShell
- Sample requests and responses
- Authorization guards verified

### 6. PostgreSQL Data Persistence ✅
- Population from `data/*.json`
- Idempotent operation
- CRUD query methods
- Safe fallback when DB unavailable

### 7. Authorization and Rate Limiting ✅
- Role-based access control demo
- Cross-family probe prevention
- Rate limit behavior (100/min JWT, 60/min assignment)

### 8. Test Execution and Results ✅
- `python -m pytest tests -q` → 86 passed
- Test categories: authz, actions, sessions, protocol
- Regression test preservation

### Troubleshooting

| Issue | Solution |
|-------|----------|
| `DATABASE_URL` not set | System uses in-memory store; all tests pass |
| Invalid JWT token | Falls back to assignment-mode auth |
| Rate limit exceeded | Reduce request frequency (60s window) |
| OpenAI API key not set | Local provider returns placeholders |
| Tool returns `ok: false` | Check error `code` and `message` fields |

### Safe Demo Data

All demonstrations use synthetic data from `data/*.json`:
- 15 students, 15 parents, 3 coaches
- No real PII or sensitive information
- JTW tokens demo-use `ST001`, `P001`, `C01` etc.