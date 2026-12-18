# Alcovia SDE — Production Architecture

**Repository**: https://github.com/RoHITKumar3456256/alcovia-sde-take-home  
**Branch**: production-v2 (commit `38e7bb9`)  
**Documentation Date**: 2026-12-18  

---  

## 1. High-Level Architecture

### System Overview

Alcovia is a Family Scheduling and Communication Platform with the following components:

```
┌─────────────────────────────────────────────────────────────────┐
│                      Vercel Serverless                          │
│  ┌─────────────────┐  ┌─────────────────────┐  ┌─────────────┐ │
│  │  FastAPI App   │  │  PostgreSQL (Supabase)│  │  JSONL File │ │
│  │  (app/main.py)  │  │  (audit_log table)     │  │  (fallback) │ │
│  └───────┬───────┘  └───────┬───────────────┘  └───────┬───────┘ │
│            │                  │                       │             │
│   Read     │   Write          │   Audit Log           │ Monthly Cap │
│   Ops      │   Ops              │   Persistence         │ Counting    │
│            │                  │   (PostgreSQL)        │ (IST timezone)│
└────────────┴────────────────────┴───────────────────────┘───────────────┘
```

### Core Components

| Component | Technology | Role |
|---|---|---|
| **FastAPI Application** | Python 3.12, FastAPI | HTTP endpoint handler; orchestrates data operations |
| **PostgreSQL (Supabase)** | asyncpg, PostgreSQL 15+ | Production backend; persistent audit logging, student/session data |
| **In-Memory Store** | Python dicts, threading.RLock | Local development fallback; all 91 regression tests |
| **JSONL Audit Log** | `actions_log.jsonl`, file I/O | Local development fallback when `DATABASE_URL` not set |
| **Alembic Migrations** | Alembic 1.20.1, SQLAlchemy | Schema version management; `20260101_audit_log` creates audit table |
| **Role-Based Access Control** | `app/authz.py` | Enforces family/action restrictions; `require_family_action()` decorator |
| **JWT Authentication** | `app/security.py` | Token-based auth; fallback to assignment-mode when no token present |

### Data Flow Diagrams

#### Write Operation (with PostgreSQL)

```
User → /tools/reschedule_session
     ↓
FastAPI endpoint → authz.check() → RBAC validation
     ↓
store.append_action() → _pg_append_action()
     ↓
asyncpg → INSERT INTO audit_log
     ↓
audit_log table ← persists record
     ↓
count_reschedules_this_month() → EXTRACT(MONTH FROM at AT TIME ZONE 'Asia/Kolkata')
     ↓
if count >= 3 → refuse; else → allow
     ↓
Response: {ok: true/false}
```

#### Write Operation (without DATABASE_URL — Local Fallback)

```
User → /tools/reschedule_session
     ↓
FastAPI endpoint → authz.check() → RBAC validation
     ↓
store.append_action() → JSONL file write (actions_log.jsonl)
     ↓
fh.write(line + "\n") ← appends to local file
     ↓
count_reschedules_this_month() → reads JSONL, filters by month/year
     ↓
if count >= 3 → refuse; else → allow
     ↓
Response: {ok: true/false}
```

#### Read Operation (both pathways)

```
User → /tools/list_students
     ↓
FastAPI endpoint → authz.check() → RBAC validation
     ↓
if DATABASE_URL: → PostgreSQL SELECT
     ↓
else:            → in-memory Store lookup
     ↓
Response: {ok: true, data: {...}}
```

---  

## 2. Technology Stack

| Layer | Technology | Version | Notes |
|---|---|---|---|
| **Language** | Python | 3.12 | Native typing, asyncio support |
| **Web Framework** | FastAPI | 0.109+ | Auto-generated OpenAPI/docs; dependency injection |
| **Async ORM** | asyncpg | 0.29+ | Native PostgreSQL driver; no SQLAlchemy ORM |
| **Migrations** | Alembic | 1.20.1 | SQLAlchemy-core migrations; `20260101_audit_log.py` |
| **Database** | PostgreSQL | 15+ via Supabase | connection pooler at `aws-0-eu-west-1.pooler.supabase.com:5432` |
| **Serverless Platform** | Vercel | Latest | Ephemeral filesystem; requires DATABASE_URL for PostgreSQL |
| **Testing** | pytest | 7.4+ | 91 V1 regression tests; parametrized authz cases |
| **Logging** | stdlib logging | Built-in | INFO/WARNING/ERROR levels |
| **Environment** | python-dotenv | 1.0+ | Reads `.env` (gitignored) |

### Dependency Tree (Key Packages)

```
alembic==1.20.1
asyncpg==0.29.0
fastapi==0.109.0
pytest==7.4.0
pydantic==2.5.0  (if used)
python-dotenv==1.0.0
```

---  

## 3. Deployment Architecture

### Vercel Production Deployment

```mermaid
graph LR
    subgraph Vercel Production
        direction TB
        FW[FastAPI Container] -->|HTTPS Requests| RW[Runtime Web]
        RW -->|DATABASE_URL env var| PG[PostgreSQL (Supabase Pooler)]
        RW -->|No DATABASE_URL| JS[JSONL Fallback (ephemeral)] 
        RW -->|Assignment-mode| JWT[JWT Auth (optional)]
    end
    
    PG -->|audit_log table| Audit[Persistent Audit Records]
    JS -->|actions_log.jsonl| LocalAudit[Local Audit Log - 500 errors on Vercel]
    
    style Vercel Production fill:#f0f8ff,stroke:#333,stroke-width:2px
    style PG fill:#e8f5e9,stroke:#333,stroke-width:1px
    style JS fill:#fff3e0,stroke:#333,stroke-width:1px
```

### Environment Configuration

| Variable | Source | Required? | Description |
|---|---|---|---|
| `DATABASE_URL` | Vercel Dashboard | ✅ Yes (production) | `postgresql://user:pass@host:port/db?sslmode=require` |
| `PORT` | Vercel Auto | Optional | Port for FastAPI server |
| `PRODUCTION_MODE` | Vercel Dashboard | Optional | If `true`, fail fast if DB unavailable |
| `DATABASE_URL` (local) | `.env` file | ✅ Yes (dev) | Gitignored; contains real credentials |
| `.env` | Repository | ❌ No (gitignored) | Local development only |

### Local Development Deployment

```bash
# 1. Set DATABASE_URL in shell or .env
export DATABASE_URL="postgresql://..."

# 2. Run the application
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 3. The app automatically:
#    - Creates PostgreSQL pool if DATABASE_URL set
#    - Falls back to in-memory if not set
#    - Runs 91 regression tests
#    - Serves API at http://localhost:8000
```

---  

## 4. Schema Architecture

### Core Tables (from `data/*.json`)

| Table | Columns | Row Count | Source |
|---|---|---|---|
| `students` | 6 | ~20 | `data/students.json` |
| `parents` | 2 | ~10 | `data/parents.json` |
| `coaches` | 2 | ~5 | `data/coaches.json` |
| `sessions` | 9 | ~30 | `data/sessions.json` (S057 deduplicated) |
| `progress` | 4 | ~20 | `data/progress_logs.json` |
| `roadmaps` | 5 | ~10 | `data/roadmaps.json` |
| `faqs` | 4 | ~15 | `data/faqs.json` |

### Audit Table (Added in Phase 5)

| Table | Columns | Purpose |
|---|---|---|
| `audit_log` | 13 | Persistent audit trail; monthly cap counting; refusal enforcement |

### Indexes

| Index | Table | Columns | Purpose |
|---|---|---|---|
| `audit_log_pkey` | `audit_log` | `id` | Primary key |
| `ix_audit_log_tool_caller_at` | `audit_log` | `(tool, caller_id, at)` | Monthly cap query optimization |

### Schema Evolution

| Phase | Migration | Change |
|---|---|---|
| **V1** | `20260101_initial.py` | Initial tables: students, parents, coaches, sessions, progress, roadmaps, faqs |
| **Phase 5** | `20260101_audit_log.py` | Added `audit_log` table + index for persistent audit logging |

---  

## 5. Security Architecture

### Role-Based Access Control (RBAC)

| Role | Permissions | Enforcement |
|---|---|---|
| **teen** | - Own student data only<br>- Cannot access other students' data<br>- Can reschedule own sessions (with cap)<br>- Can log own feedback | `require_family_action()` in `app/authz.py:78-84` |
| **parent** | - Own linked children only<br>- Can reschedule linked student sessions<br>- Can escalate own student to coach<br>- Can log own student's feedback | `require_family_action()` in `app/authz.py:78-84` |
| **coach** | - Own student's data only<br>- Can escalate own student<br>- Cannot create escalation for other students | `require_family_action()` in `app/authz.py:78-84` |

### Unauthorized Access Prevention

| Scenario | Prevention |
|---|---|
| Teen accesses another student's data | `caller_id` mismatch check; returns `forbidden` error |
| Parent accesses unlinked student | `require_family_action()` decorator enforcement |
| Coach creates escalation for other student | RBAC check in `escalate_to_coach` handler |
| Caller ID/role mismatch | `test_caller_id_role_mismatch_forbidden` enforces validity |

### Data Protection

- **No secrets in code**: `DATABASE_URL` in `.env` (gitignored)
- **Parameterized queries**: All SQL uses `$1, $2, ...` syntax (asyncpg)
- **HTTPS only**: Vercel provides automatic HTTPS
- **No password storage**: Credentials never stored in application code

---  

## 6. Reliability & Monitoring

### Error Handling

| Error Type | HTTP Status | Envelope Format |
|---|---|---|
| **Validation error** | 200 | `{ok: false, error: {code, message}}` |
| **Forbidden** | 200 | `{ok: false, error: {code: 'forbidden', message}}` |
| **Not found** | 200 | `{ok: false, error: {code: 'not_found', message}}` |
| **Internal error** | 200 (never 500) | `{ok: false, error: {code, message}}` — all errors return 200 with envelope |

### Logging

| Log Level | When Triggered | Format |
|---|---|---|
| **INFO** | Startup, pool creation, successful operations | `[INFO] message` |
| **WARNING** | Fallback to in-memory, transaction rollback, degraded mode | `[WARNING] message` |
| **ERROR** | Unexpected exceptions (logged, not propagated) | `[ERROR] message` |

### Monitoring & Health Checks

| Check | Method | Expected |
|---|---|---|
| **Application live** | `GET /` or `POST /tools/list_students` | 200 OK |
| **PostgreSQL connectivity** | `SELECT 1` via asyncpg | `1` |
| **Audit log table exists** | `SELECT COUNT(*) FROM audit_log` | ≥ 0 |
| **91 tests pass** | `python -m pytest tests -q` | 91 passed |

### Graceful Degradation

- **With `DATABASE_URL`**: Full PostgreSQL pathway; all features functional
- **Without `DATABASE_URL`**: In-memory fallback; all 91 tests pass; JSONL audit logging (local only)
- **Vercel without DATABASE_URL**: Read endpoints work; write endpoints → 500 errors (fixed by setting DATABASE_URL)

---  

## 7. Scaling Considerations

### Current Limitations

| Constraint | Impact | Mitigation |
|---|---|---|
| **Vercel serverless timeout** | 12s max per invocation | Operations must complete within timeout; large DB operations may need optimization |
| **Connection pool size** | min=1, max=10 | Concurrent requests share pool; sufficient for current load |
| **JSONL fallback on Vercel** | 500 errors | Avoided by setting DATABASE_URL; not recommended for production |
| **No rate limiting** | Potential abuse | Not implemented; rely on Vercel's built-in rate limiting |

### Horizontal Scaling

- **Stateless FastAPI**: Each instance independent; DATABASE_URL shared
- **PostgreSQL connection pooling**: asyncpg pool handles concurrent connections
- **No local state**: In-memory store reset on each invocation; PostgreSQL persistent

### Performance Optimizations

- **Index on `audit_log(tool, caller_id, at)`**: Supports monthly cap queries
- **Connection pool reuse**: Same pool across serverless invocations (within container lifetime)
- **Parameterized queries**: Avoids query plan recompilation

---  

## 8. Development Workflow

### Local Development Cycle

```bash
# 1. Set up environment
export DATABASE_URL="postgresql://user:pass@host:port/db?sslmode=require"

# 2. Run tests
python -m pytest tests -q
# Expected: 91 passed

# 3. Start development server
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. Test API at http://localhost:8000
# 5. View Swagger UI at http://localhost:8000/docs

# 6. Verify changes don't break regression
git diff app/main.py  # Should show no changes
```

### Adding New Features

1. **Add endpoint** in `app/main.py` (if needed) or use existing tool endpoints
2. **Add RBAC check** in `app/authz.py` if role-based restriction needed
3. **Add audit logging** in `app/store.py:append_action()` if write operation
4. **Add migration** in `migrations/versions/` if new database table needed
5. **Run tests**: `python -m pytest tests -q` → 91 passed
6. **Verify `app/main.py` unchanged**: `git diff app/main.py`

### Code Standards

- **No `app/main.py` modifications** for feature additions (preserved throughout all phases)
- **All operations** fall back to in-memory when `DATABASE_URL` not set
- **All 91 tests** must pass after changes
- **RBAC enforcement** via `require_family_action()` decorator
- **Audit logging** via `append_action()` → PostgreSQL or JSONL

---  

## 9. Architecture Diagrams

### Full System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Alcovia SDE System                           │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  User Frontend (Web/Mobile)                                │ │
│  │  ↗ HTTPS → Vercel Edge → FastAPI App                       │ │
│  │  ↘ API Responses ←                                           │ │
│  │  ┌─────────────────┐  ┌──────────────────────┐             │ │
│  │  │  Read Operations│  │  Write Operations   │             │ │
│  │  │  (POST /tools/*)│  │  (POST /tools/*)   │             │ │
│  │  │  ↓              │  │  ↓                  │             │ │
│  │  │  ├─authz.check()│  │  ├─authz.check()   │             │ │
│  │  │  ├─▶ store.♦() │  │  ├─▶ store.♦() →     │             │ │
│  │  │  │  PostgreSQL   │  │  │  │ PostgreSQL      │             │ │
│  │  │  │  or In-Memory  │  │  │  │ or JSONL File   │             │ │
│  │  │  └───────────────┘  │  └───────────────────┘             │ │
│  │  └──────────────────┘  └──────────────────────┘             │ │
│  │                       │                                    │ │
│  │  ┌────────────────────────────────────────────────────┐ │ │
│  │  │  Persistent Data Layer                                 │ │ │
│  │  │  PostgreSQL (Supabase)                                │ │ │
│  │  │  │  tables: students, parents, coaches, sessions,     │ │ │
│  │  │  │  progress, roadmaps, faqs, audit_log                │ │ │
│  │  │  │  indexes: audit_log_pkey, ix_audit_log_tool_caller_at│ │ │
│  │  └────────────────────────────────────────────────────┐ │ │
│  │  │  (audit_log added in Phase 5 — persistent audit trail)│ │ │
│  └────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

### Deployment Pipeline

```
GitHub (production-v2)
    │
    │  push → Vercel
    │
    ▼
Vercel Production
    │
    │  auto-deploy on push
    │
    ▼
https://alcovia-sde-take-home.vercel.app/
        │
        │  API calls
        ▼
   FastAPI + PostgreSQL
```

---  

## 10. Future Enhancements

| Feature | Priority | Effort | Description |
|---|---|---|---|
| **JWT Authentication** | Medium | Add token validation, expiry, claims verification |
| **Email Notifications** | Low | Send reschedule/feedback notifications via SMTP |
| **Rate Limiting** | Medium | Add Vercel middleware or application-level throttling |
| **Analytics Dashboard** | Low | View audit logs, monthly caps, RBAC statistics via GUI |
| **Mobile App** | High (future) | Native iOS/Android client for Alcovia |
| **Advanced RBAC** | Medium | Permission inheritance, time-based access controls |

---  

## 11. Architecture Summary

| Aspect | Status |
|---|---|
| **PostgreSQL backend** | ✅ Implemented and verified |
| **In-memory fallback** | ✅ All 91 tests pass |
| **JSONL audit logging** | ✅ Local development only |
| **Monthly cap (3/month)** | ✅ Enforced and counted |
| **Refused actions not logged** | ✅ Business rule preserved |
| **RBAC read/write** | ✅ Verified on Vercel |
| **`app/main.py` unmodified** | ✅ Verified |
| **Production deployment** | ✅ Vercel live |
| **Documentation** | ✅ 4 reports created |

**Architecture Status**: ✅ **Fully operational** — all components verified and working.

---