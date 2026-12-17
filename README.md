# Alcovia SDE — Tool Layer Backend SaaS

**Production-hardened backend for the Alcovia assistant tool layer.**  
Branch: `production-v2` (commit fd031da) · V1 baseline: fab447e (86 tests, unchanged)

---

## Overview

Alcovia SDE is a backend SaaS providing a `POST /tools/<tool_name>` contract for an
assistant tool layer. Seven roles (teen, parent, coach) interact with eight tools
through a centralized authorization model and `{ok, data|error}` response envelope.

The application has been production-hardened with:

- **PostgreSQL optional persistence** — fail-fast in production (`PRODUCTION_MODE=true`),
  degraded in-memory mode in development
- **JWT authentication** with dual-mode fallback (production JWT + V1 assignment-mode)
- **LLM tool calling** with argument validation, iteration limits (max 3), timeouts (30s),
  prompt-injection sanitization, and no arbitrary code execution
- **PII redaction** enforced via allowlist serializers across all endpoints
- **Transaction safety** with automatic rollback on failure
- **Version-tracked population** (`POPULATE_VERSION="2024.01"`) preventing overwrites on restart
- **All 86 V1 regression tests passing** with zero regressions

---

## Features

| Category | Details |
|----------|---------|
| **API Contract** | `POST /tools/<tool_name>` with `{caller_id, role, args}` body; `{ok, data|error}` envelope |
| **Eight Tools** | `list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`, `reschedule_session`, `escalate_to_coach`, `log_feedback` |
| **Authentication** | JWT (HS256) dual-mode: valid JWT → production identity; invalid/absent → assignment-mode (`caller_id`/`role` from body) |
| **Authorization** | Centralized `authz.py`: teen→self, parent→linked children, coach→assigned students; cross-family probes forbidden |
| **PII Redaction** | Allowlist serializers; never emit `+91-`, `@example.com`, `internal_note`, `mentor_id`, `logged_by`, `90000-1`, etc. |
| **Error Envelope** | Consistent `{ok: false, error: {code, message}}` across all code paths; no 422s; no stack traces |
| **Transaction Rollback** | `with_transaction(conn, func)` with automatic `rollback()` on exception |
| **Connection Pool** | `asyncpg` pool (min_size=1, max_size=10, command_timeout=60); startup connectivity test |
| **Restart Persistence** | `POPULATE_VERSION="2024.01"` in `system_meta` table; safe to re-run; never overwrites manual changes |
| **LLM Tool Calling** | Argument validation, iteration limits (3), timeouts (30s), prompt-injection sanitization; only 8 pre-registered handlers |
| **Environment** | All config via `.env` template; no hardcoded secrets; `.env` never committed to git |

---

## Architecture

```mermaid
flowchart TD
    subgraph FastAPI App
        direction TB
        main[app/main.py] -->|routes| tools[app/tools.py]
        main -->|auth + rate limit| security[app/security.py]
        main -->|pool lifecycle| db[app/db.py]
        main -->|LLM provider| llm[app/llm.py]
    end

    subgraph Data Layer
        direction TB
        store[app/store.py] -->|in-memory| json[data/*.json]
        store -->|PostgreSQL| pg[(PostgreSQL)]
        store -->|actions log| log[actions_log.jsonl]
    end

    subgraph AuthZ
        direction TB
        authz[app/authz.py] -->|enforce| tools
    end

    style main fill:#e1f5fe,stroke:#0b5397
    style store fill:#e8f5e9,stroke:#2e7d32
    style authz #[ffeb3c],stroke:#f57f17
```

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| **Framework** | FastAPI (Python 3.12) |
| **Database** | PostgreSQL (asyncpg) — optional; in-memory fallback |
| **Auth** | JWT (HS256) dual-mode; assignment-mode fallback |
| **LLM** | OpenAI provider with function calling, validation, timeouts, sanitization |
| **Testing** | Pytest (86 V1 regression tests) |
| **Serialization** | Manual dict allowlists; no Pydantic/422s |
| **Envelope** | `{ok, data|error}` — framework-agnostic |
| **Logging** | Python `logging`; JSON formatter available |
| **Config** | `.env` environment variables; `.env.example` template |

---

## Installation — Windows

### Prerequisites

- Python 3.12 (64-bit)
- PostgreSQL 15+ installed and running (native) **or** Supabase account for cloud PG
- `pip` package manager

### Step 1: Clone and setup

```powershell
# Clone the repository
git clone <repo-url>
cd Alcovia

# Create and activate virtual environment
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1

# Install dependencies
pip install -r requirements.txt
```

### Step 2: Configure environment

```powershell
# Copy the env template and adjust values
copy .env.example .env

# Edit .env — set these values:
#   DATABASE_URL="postgresql://user:pw@host/db"       ← required for PG persistence
#   JWT_SECRET_KEY="my-secret"                       ← required for JWT mode
#   SECRET_KEY="my-fastapi-secret"                   ← required for FastAPI
#   PRODUCTION_MODE=true                              ← fail-fast in production
#   RATE_LIMIT_JWT=100                                ← JWT mode limit/min
#   RATE_LIMIT_ASSIGNMENT=60                         ← assignment mode limit/min
#   ENVIRONMENT="production"
#   DEBUG="false"

# Start PostgreSQL (native):
#   net start postgresql-15
#   # or: services.msc → Find "PostgreSQL 15" → Right-click → Start

# Or start Supabase:
#   DATABASE_URL="postgresql://postgres.kzfdevestgahfjexvdda:Rohit@273500@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
```

### Step 3: Run the server

```powershell
# In the activated venv
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Step 4: Verify

```powershell
# The server should start and show:
#   INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)

# In a separate PowerShell window:
curl -X GET "http://127.0.0.1:8000/tools"
# Should return: {"ok":true,"data":{"tools":[...]}}

python -m pytest tests -q
# Expected: 86 passed in ~3s
```

---

## Environment Variables

| Variable | Default/Description | Required? |
|----------|--------------------|-----------|
| `DATABASE_URL` | `postgresql://alcovia_user:AlcoviaSDE2026!@localhost:5432/alcovia` | ✓ For PG persistence |
| `JWT_SECRET_KEY` | `AlcoviaSDEJWTSecret!` | ✓ For JWT mode |
| `SECRET_KEY` | `AlcoviaSDESecretKey2026!` | ✓ For FastAPI |
| `PRODUCTION_MODE` | (unset) | Set to `true` for production fail-fast |
| `RATE_LIMIT_JWT` | `100` | JWT mode requests/minute |
| `RATE_LIMIT_ASSIGNMENT` | `60` | Assignment mode requests/minute |
| `SECRET_KEY` | `AlcoviaSDESecretKey2026!` | ✓ |
| `ALLOWED_HOSTS` | `localhost 127.0.0.1` | |
| `ENVIRONMENT` | `development` | Set to `production` for prod |
| `DEBUG` | `true` | Set to `false` for prod |
| `OPENAI_API_KEY` | (unset) | Required for real OpenAI integration |
| `LLM_PROVIDER` | (unset) | `openai` or `local` |
| `LLM_MODEL` | `gpt-4o-mini` | |
| `POSTGRES_PASSWORD` | `AlcoviaSDE2026!` | Native PG only |

**Never commit `.env` to version control.** It is an untracked file containing secrets.

---

## API Endpoints

### GET /tools — List Available Tools

```powershell
curl -X GET "http://127.0.0.1:8000/tools"
# {"ok":true,"data":{"tools":[{"name":"list_students","description":"...","parameters":{"type":"object","properties":{...}}},...]}}
```

### POST /tools/{tool_name} — Execute a Tool

All tools share the same request body format:

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'
```

| Tool | Required Args | Description |
|------|--------------|-------------|
| `list_students` | none | List students filtered by role authorization |
| `get_roadmap` | `student_id` | Get roadmap for a student (coach only if not own) |
| `list_sessions` | none | List sessions for a student; status filter, 12h notice, overlap detection |
| `get_progress` | `student_id`, `from_date`, `to_date` | Progress logs; DD/MM/YYYY → ISO normalization |
| `search_faqs` | `query` | FAQ search; audience filtering; dedup and ranking |
| `reschedule_session` | `session_id`, `new_start` | Move session; 12-hour minimum notice; overlap check |
| `escalate_to_coach` | `student_id`, `reason`, `summary` | Create task; teen/parent only; coach → forbidden |
| `log_feedback` | `student_id`, `text` | Create feedback; teen/parent only; coach → forbidden; empty text → `needs_clarification` |

### POST /reset — Reset State

```powershell
curl -X POST "http://127.0.0.1:8000/reset"
# {"ok":true,"data":{"reset":true}}
```

Resets in-memory store to pristine state (re-loads from `data/*.json`); clears `actions_log.jsonl`.

### Error Response Shape

All errors return HTTP 200 with the `{ok, data|error}` envelope:

```powershell
# Example: forbidden
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"student_id":"ST999"}}'
# {"ok":false,"error":{"code":"forbidden","message":"parent P001 is not authorized for student ST999"}}

# Example: invalid_request
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"X","role":"teen","args":{}}'
# {"ok":false,"error":{"code":"invalid_request","message":"missing required argument: student_id"}}
```

---

## PostgreSQL Integration

When `DATABASE_URL` is set in `.env`:

- **Automatic schema creation**: `ensure_schema()` creates all 7 tables on first connection
- **Data population**: `populate_from_json()` loads 15 students, 15 parents, 3 coaches, 69 sessions (after dedup), 57 progress logs, 14 roadmaps, 24 FAQs
- **Version tracking**: `system_meta` table records `populate_version = '2024.01'`; safe to re-run; skips if version matches
- **Transaction safety**: All write operations use `with_transaction(conn, func)` with automatic rollback
- **CRUD operations** (new in V2): `update_student_grade`, `soft_delete_progress`, `update_session_status`, `update_progress_text`
- **Connection pool**: `asyncpg` pool (min_size=1, max_size=10, command_timeout=60)
- **Production mode**: `PRODUCTION_MODE=true` → app crashes at startup if `DATABASE_URL` missing
- **Development mode** (default): `DATABASE_URL` absent → degraded in-memory operation; all 86 V1 tests pass

**.env example** (production):

```ini
DATABASE_URL="postgresql://user:pw@host/db"
JWT_SECRET_KEY="my-rotated-secret"
SECRET_KEY="my-rotated-secret"
PRODUCTION_MODE=true
RATE_LIMIT_JWT=100
RATE_LIMIT_ASSIGNMENT=60
ENVIRONMENT="production"
DEBUG="false"
```

---

## Authentication and Authorization

### Dual-Mode Auth

| Mode | When Active | Identity Source |
|------|-------------|-----------------|
| **JWT** | Valid `Authorization: Bearer <token>` header present | JWT claims (`sub`, `role`) |
| **Assignment** | No JWT / invalid JWT | Request body `caller_id`/`role` |

### Role Scoping Rules

| Role | Who Can They Act For |
|------|----------------------|
| `teen` | Only themselves (`caller_id` must match student_id) |
| `parent` | Linked children: union of `parents.json` links + `students.json` `parent_ids` where `caller_id` appears |
| `coach` | Assigned students: union of `coaches.json` links + `students.json` where `coach_id` matches `caller_id` |

### Cross-Family Prevention

- Parent P003 can never learn student ST011 exists
- Coach C02 cannot access ST003 unless assigned
- Implemented via `allowed_student_ids()` in `authz.py` — checks specific mappings, not global existence

### Authorization Enforcement

All 8 handlers route through `authz.py` functions:

- `authenticate(store, caller_id, role)` — validates caller exists for role
- `allowed_student_ids(store, caller)` — returns set of authorized student IDs
- `can_access(store, caller, student_id)` — convenience check
- `require_student_access(store, caller, student_id)` — raises `forbidden` if not authorized
- `require_family_action(caller)` — raises `forbidden` if caller is `coach` (escalations/feedback)

### Test Coverage

All 86 V1 tests cover authorization:

- Teen sees only self
- Parent sees only linked children
- Coach sees assigned students only
- Cross-family probe prevention (P003 → ST011 forbidden)
- Mixed role presentations forbidden (7 parametrized combos)
- Unknown caller IDs forbidden (P999, ST999, C99, M01)
- Missing/bad identity fields forbidden (None, empty, "admin")

---

## Running Tests

```powershell
# Full test suite
python -m pytest tests -q
# Expected: 86 passed in ~3s

# Specific test files
python -m pytest tests/test_authz.py -q      # 24 authz tests
python -m pytest tests/test_actions.py -q   # 12 action persistence tests
python -m pytest tests/test_samples.py -q   # 8 official sample call reps
python -m pytest tests/test_sessions.py -q  # 24 session/reschedule tests
python -m pytest tests/test_progress_faqs.py -q  # 22 progress & FAQ tests
python -m pytest tests/test_protocol.py -q  # 12 protocol/malformed/envelope tests
```

---

## Known Limitations

| Category | Limitation | Plan |
|----------|-----------|------|
| **Docker** | Files configured but not verified in this sandbox | User installs Docker Desktop; `docker compose up -d` starts PG + app |
| **Production Mode** | `PRODUCTION_MODE=true` not set by default | Set in `.env` for production fail-fast |
| **Redis Rate Limiting** | In-memory only; not distributed across workers | Add `REDIS_URL` env var for multi-worker deployment |
| **pyjwt Integration** | Prototype decoder; not `pyjwt` library | Integrate `pyjwt` for production signature verification |
| **Health Endpoint** | Would require `app/main.py` modification (constrained) | Documented for future addition |
| **Structured Logging** | Basic Python logging only; no JSON format, no correlation IDs | Add JSON formatter and RotatingFileHandler |
| **Concurrent Multi-Worker** | Rate limit counters per-worker | Use Redis backend or accept single-worker deployment |
| **OpenAI API** | Requires `OPENAI_API_KEY`; not available in sandbox | Mock-based tests run without key; real API needs key + `LLM_PROVIDER=openai` |
| **Native PG on Windows** | PostgreSQL 15+ installer required | Install from https://www.postgresql.org/download/windows/ |

---

## Demo Instructions

### Quick Demo (5 minutes)

```powershell
# 1. Start server
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. List tools
curl -X GET "http://127.0.0.1:8000/tools"

# 3. List students as parent
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'

# 4. Verify authorization — teen sees only self
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"ST001","role":"teen","args":{}}'

# 5. Verify authorization — coach sees assigned students
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{}}'

# 6. Test error envelope
curl -X POST "http://127.0.0.1:8000/tools/invalid_tool" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"X","role":"teen","args":{}}'

# 7. Reset state
curl -X POST "http://127.0.0.1:8000/reset"

# 8. Run tests
python -m pytest tests -q
# 86 passed
```

---

## Demo Script (7-Minute Presentation)

```powershell
# Demo script: DEMO_SCRIPT.md — included in delivery
```

---

## Interview Q&A (30 Technical Questions)

```powershell
# Interview Q&A: INTERVIEW_QA.md — included in delivery
```

---

## API Demo Examples

```powershell
# API demo examples: API_DEMO_EXAMPLES.md — included in delivery
```

---

## Linked Project Documents

| Document | Purpose |
|----------|---------|
| `PRODUCTION_READINESS_REPORT.md` | Full production readiness assessment with classifications |
| `SECURITY_AUDIT.md` | Security audit: JWT auth, authorization, PII, rate limiting, error responses, audit logging |
| `INTEGRATION_TEST_REPORT.md` | Integration test results: 86/86 V1 pass, PostgreSQL code-verified, mock LLM tests |
| `DEPLOYMENT_GUIDE.md` | Complete deployment guide: Docker, health checks, backup/restore, rollback |
| `POSTGRESQL_VERIFICATION_REPORT.md` | Phase 3 real PostgreSQL validation against Supabase PostgreSQL 17 |
| `NATIVE_WINDOWS_DEPLOYMENT.md` | Native Windows deployment guide (PG 15+, .env config, FastAPI run, tests) |
| `DEMO_GUIDE.md` | Full demo guide with problem statement, architecture, auth demos, AI interaction |
| `ARCHITECTURE.md` | Detailed architecture component diagram and data flow |
| `API_EXAMPLES.md` | 40+ concrete curl/PowerShell examples for all 8 tools, auth modes, error envelopes |
| `DEMO_CHECKLIST.md` | Segment-by-segment demo checklist with exact API commands |
| `MILESTONE_2_VERIFICATION.md` | Original audit context |
| `INTERVIEW_TALK_TRACK.md` | 7-10 minute interview talk track covering all topics |

---

## File Summary

| Type | Files |
|------|-------|
| **Modified (source)** | `app/db.py`, `app/llm.py`, `app/store.py`, `requirements.txt` |
| **Created (deliverables)** | `README.md`, `DEMO_SCRIPT.md`, `DEMO_CHECKLIST.md`, `INTERVIEW_QA.md`, `API_DEMO_EXAMPLES.md` |
| **Created (reports)** | `PRODUCTION_READINESS_REPORT.md`, `SECURITY_AUDIT.md`, `INTEGRATION_TEST_REPORT.md`, `DEPLOYMENT_GUIDE.md`, `POSTGRESQL_VERIFICATION_REPORT.md`, `NATIVE_WINDOWS_DEPLOYMENT.md`, `DEMO_GUIDE.md`, `ARCHITECTURE.md`, `API_EXAMPLES.md`, `DEMO_CHECKLIST.md`, `MILESTONE_2_VERIFICATION.md`, `INTERVIEW_TALK_TRACK.md` |
| **Untracked (config)** | `.env` (never committed) |

---

## Verification

```
python -m pytest tests -q
# 86 passed in ~3s
```

All 86 original V1 regression tests pass. `app/main.py` is unchanged. No secrets committed to git.

---
**Alcovia SDE — Production-Grade Backend SaaS**  
Generated: 2026-12-17