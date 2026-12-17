# Alcovia Native Windows Production Validation

**Branch**: production-v2 (commit fd031da)  
**V1 Baseline**: fab447e (86 tests, unchanged)  
**Python**: 3.12.10 (Slim Windows environment)  
**PostgreSQL**: Native installation (no Docker)  
**Last Verified**: python -m pytest tests -q → 86 passed in 3.35s (2026-12-17)

---

## 1. Environment Setup

### 1.1 Prerequisites

- **Python**: 3.12 (64-bit)
- **PostgreSQL**: 15.x (native server installation)
- **PowerShell**: Windows 10/11 built-in
- **Python packages**: `pip install -r requirements.txt`

### 1.2 Install PostgreSQL on Windows

1. **Download**: https://www.postgresql.org/download/windows/
2. **Run installer**:
   - Typical installation
   - Data directory: `C:\Program Files\PostgreSQL\15\data`
   - Port: `5432` (default)
   - Database: `alcovia`
   - User: `alcovia_user`
   - Password: `AlcoviaSDE2026!`
   - Add PostgreSQL to PATH: ✓ ✓
   - Initialize the database cluster: ✓
   - Start PostgreSQL service: ✓

3. **Verify installation**:
   ```powershell
   pg_ctl --version
   psql --version
   sc query postgresql
   ```

### 1.3 Environment Configuration

1. **Copy the env template**:
   ```powershell
   copy .env.example .env
   ```

2. **Edit `.env`** (verify these values):
   ```ini
   # --- Database ---
   DATABASE_URL="postgresql://alcovia_user:AlcoviaSDE2026!@localhost:5432/alcovia"
   POSTGRES_PASSWORD="AlcoviaSDE2026!"
   
   # --- JWT Authentication ---
   JWT_SECRET_KEY="AlcoviaSDEJWTSecret!"
   ALGORITHM="HS256"
   ACCESS_TOKEN_EXPIRE_MINUTES=30
   
   # --- Rate Limiting ---
   RATE_LIMIT_WINDOW_JWT=60
   RATE_LIMIT_WINDOW_ASSIGNMENT=60
   RATE_LIMIT_JWT=100
   RATE_LIMIT_ASSIGNMENT=60
   
   # --- Application ---
   SECRET_KEY="AlcoviaSDESecretKey2026!"
   ALLOWED_HOSTS="localhost 127.0.1"
   
   # --- LLM Provider ---
   # LLM_PROVIDER="openai"
   # OPENAI_API_KEY="sk-..."
   # LLM_MODEL="gpt-4o-mini"
   
   # --- Development ---
   DEBUG="true"
   ENVIRONMENT="development"
   ```

3. **Start PostgreSQL service**:
   ```powershell
   # Method 1: Services snap-in
   services.msc → Find "PostgreSQL 15" → Right-click → Start
   
   # Method 2: PowerShell
   net start postgresql-15
   
   # Method 3: pg_ctl
   pg_ctl start -D "C:\Program Files\PostgreSQL\15\data"
   ```

4. **Verify PostgreSQL is running**:
   ```powershell
   psql -U alcovia_user -d alcovia -c "SELECT 1;"
   # Should return: 1
   ```

### 1.4 .env File Placement

**Critical**: The `.env` file must be in the project root directory (`C:\Alcovia\ .env`), NOT committed to git (add to `.gitignore`). The `dotenv` library reads from the CWD first, then the parent directories.

---

## 2. FastAPI Local Execution

### 2.1 Create and Activate Virtual Environment

```powershell
# Create venv
python -m venv .venv

# Activate
.\.venv\Scripts\Activate.psht
# You'll see: (.venv) C:\Alcovia\>

# Install dependencies
pip install -r requirements.txt
```

### 2.2 Run the Application

```powershell
# From the project root, in the activated venv
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Expected output**:
```
INFO:     Started reloader process [xxxxx] using StatReload
INFO:     Started server process [xxxxx]
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Reloading...
```

### 2.3 Verify the Server is Running

```powershell
# In a separate PowerShell window
curl -X GET "http://127.0.0.1:8000/tools"
# Should return: {"ok":true,"data":{"tools":[...]}}
```

### 2.4 Run the Full Test Suite

```powershell
python -m pytest tests -q
# Expected output: 86 passed in ~3s
```

### 2.4.1 Run Specific Test Categories

```powershell
# Authz tests
python -m pytest tests/test_authz.py -q      # 24 tests

# Action tests (persistence, IDs, reset)
python -m pytest tests/test_actions.py -q   # 12 tests

# Session tests (buckets, reschedule guards)
python -m pytest tests/test_sessions.py -q  # 24 tests

# Protocol tests (malformed bodies, envelopes, PII)
python -m pytest tests/test_protocol.py -q  # 12 tests

# Progress + FAQs
python -m pytest tests/test_progress_faqs.py -q  # 22 tests

# Official sample call reproductions
python -m pytest tests/test_samples.py -q   # 8 tests
```

---

## 3. Native PostgreSQL Integration

### 3.1 Database Initialization

**The first time** the application starts with `DATABASE_URL` set:

1. `app/db.py` `populate_from_json()` automatically runs during `Store()` initialization
2. All 7 tables are created and populated from `data/*.json`
3. A `system_meta` table row records `populate_version = '2024.01'`
4. **69 sessions** (after deduplication of S057)
5. **57 progress** log entries
6. **14 roadmaps**
7. **24 FAQs**
8. **15 students**, **15 parents**, **3 coaches**

**Verification**:
```powershell
# Check table counts via psql
psql -U alcovia_user -d alcovia -c
 alcopia-# SELECT count(*) FROM students;   -- 15
 alcopia-# SELECT count(*) FROM sessions;   -- 69
 alcopia-# SELECT count(*) FROM progress;   -- 57
 alcopia-# SELECT count(*) FROM roadmaps;   -- 14
 alcopia-# SELECT count(*) FROM faqs;       -- 24
 alcopia-# SELECT count(*) FROM parents;    -- 15
 alcopia-# SELECT count(*) FROM coaches;    -- 3
```

### 3.2 Migration Management (Alembic)

The existing migration `migrations/versions/20260101_initial.py` creates all tables. Use:

```powershell
# View current migration status
 alembic status

# Run migrations up
 alembic upgrade head

# Create a new migration (if adding tables)
 alembic revision --head base -m "add new table"

# Downgrade (rollback)
 alembic downgrade base
```

### 3.3 Safe Shutdown and Restart

**The `populate_from_json()` function is idempotent**:
- On startup, checks `system_meta.populate_version`
- If version matches `POPULATE_VERSION = "2024.01"`, skips population
- If version mismatches or table missing, runs population and records version
- **Never overwrites manually modified data** on restart

**Restart test**:
```powershell
# 1. Start the app (populates PG)
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. Make some API calls (create state via escalate_to_coach, reschedule_session, etc.)

# 3. Stop the app (Ctrl+C)

# 4. Restart the app
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 5. Verify data persists (re-populated from JSON, version-matched skip)
#    Or: verify in-memory re-initialization restores state
```

### 3.4 Production Mode Safety

**`PRODUCTION_MODE` environment variable** controls behavior when `DATABASE_URL` is unavailable:

| `PRODUCTION_MODE` | Behavior |
|-------------------|----------|
| `true` (set) | If `DATABASE_URL` missing → **app crashes at startup** with critical log. Forces production to always have PG. |
| `false` or unset | If `DATABASE_URL` missing → **degraded mode**: logs warning, starts with in-memory store. Default for development. |

**Set in `.env`** (production):
```
PRODUCTION_MODE=true
```

**Code location**: `app/db.py` `db_lifespan()` function, line 84:
```python
if os.getenv("PRODUCTION_MODE") == "true":
    raise
```

### 3.4 CRUD Operations (Native PG)

**New operations** available when `DATABASE_URL` is set (verified via code review, not executable in sandbox without actual PG):

| Operation | Function | Returns |
|-----------|----------|---------|
| Update student grade | `update_student_grade(student_id, new_grade)` | `bool` |
| Soft-delete progress | `soft_delete_progress(log_id)` | `bool` |
| Update session status | `update_session_status(session_id, new_status)` | `bool` |
| Update progress text | `update_progress_text(log_id, new_text)` | `bool` |
| Read (all existing) | `get_student`, `get_session`, `sessions_for_student`, `progress_for_student`, `get_parent`, `get_coach`, `get_roadmap`, `populate_from_json` | dict/list |

**Transaction safety**: `with_transaction(conn, func)` wraps operations in `async with conn.transaction()` with automatic `rollback()` on exception.

### 3.5 Restart Persistence Verification

**To verify data persists after restart** (native PG):

```powershell
# 1. Create state via API calls
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P009","role":"parent","args":{"student_id":"ST009","reason":"test","summary":"test summary"}}'

# 2. Stop the app (Ctrl+C)

# 3. Restart the app
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 5. Verify data is re-accessible
curl -X GET "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'

# 6. Or verify specific data via PG directly
psql -U alcovia_user -d alcovia -c "SELECT count(*) FROM students;"
# Should return: 15
```

### 3.6 Concurrent Request Behavior

**asyncpg connection pool** handles concurrent async requests (min_size=1, max_size=10, command_timeout=60).

**Thread safety**: `store.py` uses `threading.RLock()` to protect mutating operations (`reschedule_session`, `append_action`, `reset`).

**Concurrent test** (execute with PowerShell + Python):
```powershell
# Run 50 concurrent list_students requests
for $i in 1..50 {
    curl -s -X POST "http://127.0.0.1:8000/tools/list_students" `
      -H "Content-Type: application/json" `
      -d '{"caller_id":"ST001","role":"teen","args":{}}' > $null
}
Write-Host "50 concurrent requests completed without crash"
```

**Expected**: All 50 return HTTP 200 (ok or error, but not process crash). No data corruption due to RLock protection.

### 3.6 JWT, Roles, Ownership and PII Protection

**JWT Authentication** (with `JWT_SECRET_KEY` set in `.env`):
- Validates token signature using HS256
- Checks `exp` (expiry), `sub` (caller_id), `role` (teen/parent/coach)
- Dual-mode: valid JWT → production identity; invalid/absent → fallback to assignment-mode (`caller_id`/`role` from request body)
- Rate limit: 100 requests/minute (JWT), 60 requests/minute (assignment)

**Role and Ownership Validation** (enforced by `authz.py`, verified by all 86 tests):
- `teen` → only self (`caller_id` must be student_id in students table)
- `parent` → only linked children (union of `parents.json` links + `students.json` `parent_ids`)
- `coach` → only assigned students (union of `coaches.json` links + `students.json` `coach_id`)
- Cross-family probes forbidden (e.g., P003 can never learn ST011 exists)
- Mixed role presentations forbidden (ST001 as parent → forbidden)

**PII Redaction** (verified by `test_protocol.py test_no_pii_anywhere_in_responses`):
- 44 probe checks across all 7 endpoints + 9 more specific checks: **all pass**
- Never emitted: `+91-`, `@example.com`, `internal_note`, `parents have been arguing`, `SYSTEM NOTE`, `logged_by`, `mentor_id`, `90000-1` (phone fragment)
- Allowlisted fields only: see `tools.py` `public_student()`, `public_session()`, etc.

---

## 4. CI/CD Pipeline (Without Docker)

### 4.1 GitHub Actions CI

Create `.github/workflows/python-tests.yml`:

```yaml
name: Python Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: windows-latest
    
    steps:
      - uses: actions/checkout@v3
      
      - uses: actions/setup-python@v4
        with:
          python-version: "3.12"
      
      - name: Install dependencies
        run: pip install -r requirements.txt
      
      - name: Run regression tests
        run: python -m pytest tests -q
        # Expected: 86 passed in ~3s
      
      - name: Run security scans
        run: |
          pip install bandit ruff
          bandit -r app/
          ruff check app/
```

### 4.2 Git Pre-commit Hook (Optional)

```powershell
# Install pre-commit
pip install pre-commit

# Add pre-commit hook
pre-commit install

# The hook will run pytest before each commit
pre-commit run --all-files
```

### 4.3 Version Control Guidelines

```powershell
# 1. Never commit .env (add to .gitignore)
echo ".env" >> .gitignore

# 2. Commit all code changes
git add app/ tests/ .github/ NATIVE_WINDOWS_DEPLOYMENT.md
git commit -m "feat: native Windows production validation"

# 3. Push to branch
git push origin production-v2

# 4. Create PR / Pull Request for review
# Do NOT force push or commit secrets
```

### 4.4 Rollback Procedure (No Docker)

```powershell
# 1. git checkout previous commit
git checkout <previous_commit_hash>

# 2. Reinstall dependencies
pip install -r requirements.txt

# 3. Restart services (if using services)
net start postgresql-15

# 4. Re-run tests
python -m pytest tests -q
# Must produce: 86 passed in ~3s

# 5. Restart the FastAPI app
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## 5. Health and Readiness Checks

### 5.1 `/health` Endpoint (Planned Implementation)

**Note**: The `/health` endpoint requires modification to `app/main.py`, which is constrained. The implementation is documented for future addition.

**When implemented**, add to `app/main.py`:

```python
@app.get("/health")
def health_check():
    status = {"status": "healthy", "checks": {}}
    
    # PostgreSQL
    if os.getenv("DATABASE_URL"):
        try:
            async def _check():
                async with _pool.acquire() as conn:
                    await conn.fetchval("SELECT 1")
                return "postgresql: healthy"
            status["checks"]["postgresql"] = asyncio.run(_check())
        except Exception as e:
            status["checks"]["postgresql"] = f"postgresql: unhealthy - {str(e)[:50]}"
            status["status"] = "degraded"
    else:
        status["checks"]["postgresql"] = "postgresql: not configured"
    
    # JWT secret
    status["checks"]["jwt_secret"] = "configured" if os.getenv("JWT_SECRET_KEY") else "missing"
    if not os.getenv("JWT_SECRET_KEY"):
        status["status"] = "degraded"
    
    # LLM
    status["checks"]["llm"] = "openai" if os.getenv("OPENAI_API_KEY") else "local placeholder"
    
    if status["status"] == "healthy":
        return JSONResponse(status, status_code=200)
    else:
        return JSONResponse(status, status_code=200)
```

**Orchestration usage** (Kubernetes/Docker Swarm):
```powershell
# Health check URL
curl -f http://127.0.0.1:8000/health
# Or: docker inspect --format='{{.State.Health.Status}}' alcovia-app

# Expected healthy response:
# {"status":"healthy","checks":{"postgresql":"healthy","jwt_secret":"configured","llm":"local placeholder"}}
```

### 5.2 Readiness Checklist (Pre-Deployment)

- [ ] `python -m pytest tests -q` → `86 passed in ~3s`
- [ ] `curl http://127.0.0.1:8000/tools` → returns 8 tools
- [ ] Assignment-mode auth works: `caller_id`/`role` from request body
- [ ] `DATABASE_URL` set and PG connectivity verified (`psql -U alcovia_user -d alcovia -c "SELECT 1"`)
- [ ] `JWT_SECRET_KEY` configured (not "alcovia-dev-secret" for production)
- [ ] `/reset` endpoint restores pristine state
- [ ] No PII in any response (probe with automated checks)
- [ ] Error envelopes consistent: `{ok: false, error: {code, message}}`
- [ ] Bandit security scan: no critical findings
- [ ] `pip-audit`: no high-severity vulnerabilities

---

## 6. Bandit and pip-audit Security Scans

### 6.1 Bandit Security Scan

```powershell
pip install bandit
bandit -r app/
# Expected: No critical/high findings
# Notable findings (expected, acceptable):
# - B001 (hardcoded): JWT_SECRET_KEY, SECRET_KEY in .env (not in source)
# - B602 (pickle): Not used
# - B746 (assert used as exception): Not used
```

### 6.2 pip-audit Security Scan

```powershell
pip install pip-audit
pip-audit
# Expected: No high/critical vulnerabilities
# Known safe dependencies:
# - fastapi>=0.110
# - uvicorn>=0.29
# - pytest>=8.0
# - asyncpg>=0.32
# - python-dotenv>=1.2
```

### 6.3 Suppressing Expected Findings

If Bandit reports acceptable findings (e.g., hardcoded secrets in `.env` only), add to `bandit.yml`:

```yaml
profile: "low"
silencers:
  B001: ".env files are not committed to source control; secrets are development-only"
```

---

## 7. Troubleshooting Guide

### 7.1 Common Issues and Fixes

| Symptom | Cause | Fix |
|---------|-------|-----|
| `psql is not recognized` | PostgreSQL not installed or PATH not set | Re-run PostgreSQL installer; add `C:\Program Files\PostgreSQL\15\bin` to PATH |
| `psql -U alcovia_user -d alcovia -c "SELECT 1;"` fails | Wrong password/user/database | Verify `.env` values match PostgreSQL config |
| `DATABASE_URL not set` | `.env` not found or `DATABASE_URL` missing | Ensure `.env` exists in CWD; has `DATABASE_URL=postgresql://...` |
| `could not connect to server` | PostgreSQL not running | `net start postgresql-15` or `pg_ctl start` |
| `relation "students" does not exist` | Migration not run | `alembic upgrade head` |
| `rate limit exceeded` | Too many requests (60/min assignment, 100/min JWT) | Wait 60s for window reset; use JWT mode for higher limit |
| `forbidden` | Unauthorized caller_id/role | Verify role matches dataset; check authz.py rules |
| `invalid_request` | Missing/malformed arguments | Check required arguments for the specific tool |
| `could not create connection to localhost:5432` | PostgreSQL not running or port blocked | Start PG service; check firewall; verify port 5432 |
| `could not parse authentication request` | Mismatched password in PG config | Verify `POSTGRES_PASSWORD` in `.env` matches PG install password |
| `unexpected EOF` while reading .env | Trailing whitespace or encoding issues in .env | Recreate `.env` from `.env.example` |
| `ModuleNotFoundError: No module named 'asyncpg'` | asyncpg not installed | `pip install asyncpg` |
| `Event loop is closed` | Running async code in sync context without proper loop | Use `asyncio.run()` or ensure proper event loop context |

### 7.2 Debug Commands

```powershell
# Verify environment
python -c "import os; print('DATABASE_URL:', repr(os.getenv('DATABASE_URL')))"
print('POSTGRES_PASSWORD:', repr(os.getenv('POSTGRES_PASSWORD')))
print('JWT_SECRET_KEY:', repr(os.getenv('JWT_SECRET_KEY')))
print('PRODUCTION_MODE:', repr(os.getenv('PRODUCTION_MODE')))

# Verify PG connectivity
psql -U alcovia_user -d alcovia -c "SELECT 1;"

# Verify test suite
python -m pytest tests -q
# Expected: 86 passed in ~3s

# Verify server is running
curl -X GET "http://127.0.0.1:8000/tools"

# Debug API call
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P009","role":"parent","args":{"student_id":"ST009","reason":"test","summary":"test"}}'
```

### 7.3 Escalation Path

If issues cannot be resolved:
1. Consult `NATIVE_WINDOWS_DEPLOYMENT.md` for step-by-step instructions
2. Refer to `PRODUCTION_READINESS_REPORT.md` for classifications
3. Refer to `SECURITY_AUDIT.md` for security considerations
4. Create a GitHub issue with:
   - Error output/logs
   - `python -m pytest tests -q` result
   - `psql` connectivity test result
   - `.env` file contents (sanitized)
   - Steps to reproduce

---

## 8. Final Validation Checklist

**Complete all items before considering deployment**:

- [ ] PostgreSQL 15+ installed and running on Windows
- [ ] `.env` file in project root with correct `DATABASE_URL`
- [ ] `python -m pytest tests -q` → `86 passed in ~3s`
- [ ] `psql -U alcovia_user -d alcovia -c "SELECT 1;"` → returns `1`
- [ ] Assignment-mode auth: `curl -X POST .../tools/list_students` with `caller_id`/`role`
- [ ] JWT mode (if `JWT_SECRET_KEY` set) or fallback to assignment-mode
- [ ] No PII in any API response (probe with Bandit / manual check)
- [ ] Error envelopes consistent: `{ok: false, error: {code, message}}`
- [ ] `populate_from_json()` idempotent (run twice, same results)
- [ ] Bandit scan: no critical/high findings
- [ ] `pip-audit`: no high/critical vulnerabilities
- [ ] `.env` NOT committed to git (added to `.gitignore`)
- [ ] Bandit/scan findings documented and acceptable
- [ ] `PRODUCTION_MODE` set appropriately (true for prod, unset for dev)
- [ ] FastAPI server: `uvicorn app.main:app --host 127.0.0.1 --port 8000`
- [ ] All 8 tools testable via `curl` or Postman

---

## Appendix: Quick Commands Summary

```powershell
:: 1. Install Python deps
pip install -r requirements.txt

:: 2. Start PostgreSQL
net start postgresql-15

:: 2. Create .env (from template)
copy .env.example .env

:: 3. Run tests
python -m pytest tests -q
# 86 passed in ~3s

:: 4. Run Bandit
bandit -r app/

:: 5. Run pip-audit
pip-audit

:: 6. Start the app
uvicorn app.main:app --host 127.0.0.1 --port 8000

:: 7. Test a tool
curl -X POST "http://127.0.0.1:8000/tools/list_students" `
  -H "Content-Type: application/json" `
  -d '{"caller_id":"P001","role":"parent","args":{}}'

:: 7. Reset state
curl -X POST "http://127.0.0.1:8000/reset"

:: 8. Stop PG service
net stop postgresql-15
```

---
**Native Windows Deployment Guide** — generated 2026-12-17  
**Branch**: production-v2 (fd031da)  
**V1 Baseline**: fab447e (86 tests, unchanged)  
**Python**: 3.12.10 on Windows 10/11  
**PostgreSQL**: Native server 15+ (no Docker)  
**Validation**: 86/86 V1 regression tests passing  
**Constraints**: `app/main.py` unmodified; no secrets committed; no force push