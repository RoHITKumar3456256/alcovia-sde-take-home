# Alcovia SDE — Demo Guide

**Repository**: https://github.com/RoHITKumar3456256/alcovia-sde-take-home  
**Branch**: production-v2  
**Last Updated**: 2026-12-18  
**Vercel URL**: https://alcovia-sde-take-home.vercel.app/  

---  

## 1. Quick Start — Local Development

### Prerequisites

- Python 3.12+
- `pip install -r requirements.txt`
- Supabase account (for PostgreSQL backend)

### Environment Setup

```bash
# Copy .env (gitignored) and fill in DATABASE_URL
# or set the env var directly:
export DATABASE_URL="postgresql://postgres.kzfdevestgahfjexvdda:Rohit%40273500@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
```

### Running the Application

```bash
# Start the FastAPI server
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Or use the built-in runner
python -m app.main
```

### Running Tests

```bash
python -m pytest tests -q
# Expected: 91 passed
```

### Accessing the API

- **Local**: http://localhost:8000
- **Documentation**: http://localhost:8000/docs (Swagger UI)

---  

## 2. Quick Start — Vercel Production

### Deployment

The application is deployed on Vercel at:
**https://alcovia-sde-take-home.vercel.app/**

The deployment uses the `production-v2` branch (commit `38e7bb9`). The `DATABASE_URL` environment variable must be set on the Vercel dashboard for PostgreSQL connectivity.

### Accessing the API

- **Production URL**: https://alcovia-sde-take-home.vercel.app/
- **Swagger UI**: https://alcovia-sde-take-home.vercel.app/docs

---  

## 3. Daily Operations — Common Tasks

### Reset Data

```bash
POST /tools/reset
```
Resets the in-memory store to the pristine dataset + empty action log.

### List Students (Parent)

```bash
POST /tools/list_students
{
  "caller_id": "P001",
  "role": "parent",
  "args": {}
}
```

### List Sessions (Teen)

```bash
POST /tools/list_sessions
{
  "caller_id": "ST001",
  "role": "teen",
  "args": {"student_id": "ST001", "status": "upcoming"}
}
```

### Reschedule Session (Parent)

```bash
POST /tools/reschedule_session
{
  "caller_id": "P014",
  "role": "parent",
  "args": {
    "session_id": "S067",
    "new_datetime": "2027-06-01T10:00:00+05:30"
  }
}
```

### Monthly Cap Behavior

- **3 reschedules per month** allowed per student
- **4th reschedule** in the same calendar month is **refused** (returns `ok: false`)
- Refused actions are **not logged** to the audit trail
- Cap is counted in **IST (Asia/Kolkata, UTC+5:30)** timezone

### Winter Break Enforcement

- **No sessions scheduled** between 30 Dec and 3 Jan (IST)
- Attempts to reschedule/modify during this period are **refused** and **not logged**

---  

## 4. Debug & Verification

### Run Local Test Suite

```bash
python -m pytest tests -q
# Expected: 91 passed, 0 failed
```

### Verify PostgreSQL Connectivity

```bash
# Check if DATABASE_URL is set
echo $DATABASE_URL

# Test connectivity (internal)
python -c "from app.db import _pool; print('Pool active:', _pool is not None)"
```

### Verify Audit Records

```bash
# Check audit_log table via direct DB query
psql "$DATABASE_URL" -c "SELECT * FROM audit_log ORDER BY id DESC LIMIT 5;"
```

### Check Monthly Cap Count

```bash
# Internal check
python -c "
from app.db import count_reschedules_this_month
# Count reschedules for student ST014 in current month
"
```

---  

## 5. Known Issues & Limitations

| Issue | Severity | Notes |
|---|---|---|
| **JWT authentication** | LOW | Assignment-mode works without valid token; JWT token validation not tested on Vercel |
| **Swagger UI** | MEDIUM | Available at `/docs` endpoint on both local and Vercel |
| **Vercel 500 errors (no DATABASE_URL)** | HIGH | Fixed by setting DATABASE_URL — app falls back to PostgreSQL pathway |
| **CORS configuration** | MEDIUM | May need adjustment for production origins |

---  

## 6. Version & History

| Version | Date | Changes |
|---|---|---|
| **V1** | — | Initial in-memory implementation; 91 regression tests |
| **V2 (Phase 5)** | 2026-12-18 | PostgreSQL audit logging; monthly cap; RBAC verification; Vercel deployment fixes |

---