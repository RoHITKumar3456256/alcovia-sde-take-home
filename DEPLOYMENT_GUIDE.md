# Alcovia SDE — Deployment Guide

**Branch**: production-v2 (commit c1ab073)  
**V1 Reference**: fab447e (86 tests, unchanged)  
**Last Verified**: python -m pytest tests -q → 86 passed (2026-12-17)

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Local Development](#2-local-development)
3. [Docker Deployment](#3-docker-deployment)
4. [Production Configuration](#4-production-configuration)
5. [Health Checks](#5-health-checks)
6. [Backup and Recovery](#6-backup-and-recovery)
7. [Rollback Procedure](#7-rollback-procedure)
8. [Monitoring and Metrics](#8-metrics)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. Prerequisites

### 1.1 System Requirements

- **Operating System**: Windows 10/11 or Linux (Ubuntu 22.04+) / macOS
- **Python**: 3.12 (as specified in `runtime.txt` — implied by `python:3.12-slim` Docker image)
- **pip**: Python package installer (included with Python)
- **Git**: For version control and rollback

### 1.2 Python Dependencies

```powershell
# From the project root
pip install -r requirements.txt
```

**`requirements.txt`** (verified packages):
```
fastapi>=0.110
uvicorn>=0.29
pytest>=8.0
httpx>=0.27
alembic>=1.20
asyncpg>=0.32
python-dotenv>=1.2
```

### 1.3 Optional Dependments for Production

| Feature | Package | Installation |
|---------|---------|--------------|
| Redis-backed rate limiting | `redis` | `pip install redis` |
| JWT py verification | `pyjwt` (jwt) | `pip install pyjwt` |
| Prometheus metrics | `prometheus-fastapi-instrumentator` | `pip install prometheus-fastapi-instrumentator` |
| Structured logging | `structlog` | `pip install structlog` |

### 1.4 Environment Setup

```powershell
# Copy the template and adjust
copy .env.example .env

# Required environment variables (see section 4):
# - DATABASE_URL (optional; leave unset for in-memory mode)
# - JWT_SECRET_KEY (required for JWT mode)
# - SECRET_KEY (required for FastAPI)
# - LLM_PROVIDER (optional; "openai" or "local", default "unset")
# - OPENAI_API_KEY (required if LLM_PROVIDER=openai)
# - Other vars documented in .env.example
```

---

## 2. Local Development

### 2.1 Start the Server

```powershell
# From the project root
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2.2 Run the Test Suite

```powershell
python -m pytest tests -q
# Output: 86 passed in ~3s
```

### 2.3 Verify the API

```powershell
# List available tools
curl -X GET "http://127.0.0.1:8000/tools"

# List students as parent
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'

# Reset state (important between demo segments)
curl -X POST "http://127.0.0.1:8000/reset"
```

### 2.4 Development Workflow

```powershell
# 1. Make code changes
# 2. Run tests: python -m pytest tests -q
# 3. Verify: all 86 must pass before commit
# 4. Commit: git add . && git commit -m "descriptive message"
# 5. Push: git push origin production-v2
# 6. Deploy (see Docker deployment below)
```

---

## 3. Docker Deployment

### 3.1 Docker Compose (Development & Semi-Production)

```powershell
# From the project root
docker compose up -d
```

**Services Started**:
- **postgres**: PostgreSQL 15-Alpine database
- **app**: FastAPI application (runs pytest, then uvicorn)

**Docker Compose File** (`docker-compose.yml`) — verified structure:

```yaml
version: "3.9"
services:
  postgres:
    image: postgres:15-alpine
    container_name: alcovia-postgres
    environment:
      POSTGRES_DB: alcovia
      POSTGRES_USER: alcovia_user
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-AlcoviaSDE2026!}
    volumes:
      - pg_data:/var/lib/postgresql/data
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U alcovia_user -d alcovia"]
      interval: 10s; timeout: 5s; retries: 5

  app:
    build: .
    container_name: alcovia-app
    depends_on:
      postgres: condition: service_healthy
    environment:
      DATABASE_URL: "postgresql://alcovia_user:${POSTGRES_PASSWORD:-AlcoviaSDE2026!}@postgres:5432/alcovia"
      SECRET_KEY: ${SECRET_KEY:-AlcoviaSDESecretKey2026!}
      ALLOWED_HOSTS: "localhost 127.0.0.1 [::1]"
      RATE_LIMIT_WINDOW_JWT: "60"
      RATE_LIMIT_WINDOW_ASSIGNMENT: "60"
      JWT_SECRET_KEY: "${JWT_SECRET:-AlcoviaSDEJWTSecret!}"
    ports: ["8000:8000"]
    volumes: ["./:/app"]
    command: "sh -c 'python -m pytest tests -q && uvicorn app.main:app --host 127.0.0.1 --port 8000'"
```

**Needed Enhancements** (for production — documented in this guide):
- Add `restart: unless-stopped` or `restart: always` to service definitions
- Add resource limits: `mem_limit: 512m`, `cpus: "0.5"`
- Add `.env` file referencing instead of inline env vars
- Add HEALTHCHECK for FastAPI app (see section 5)
- Consider `.env` file instead of inline env var substitution

### 3.2 Dockerfile

```dockerfile
FROM python:3.12-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends gcc && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ /app/app/

# Set environment
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Default command: run tests, then start server
CMD "sh -c 'python -m pytest tests -q && uvicorn app.main:app --host 127.0.0.1 --port 8000'"
```

**Needed Enhancements**:
- Add HEALTHCHECK instruction: `HEALTHCHECK --interval=30s --timeout=10s CMD curl -f http://127.0.0.1:8000/health || exit 1`
- Consider multi-stage build for smaller final image (currently ~150MB with gcc)

### 3.3 Manual Start (Without Docker)

```powershell
# 1. Install dependencies
pip install -r requirements.txt

# 2. Start the server
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. In another terminal, verify
curl -X GET "http://127.0.0.1:8000/tools"

# 4. Run tests (in separate terminal)
python -m pytest tests -q
# 86 passed in ~3s
```

---

## 4. Production Configuration

### 4.1 Environment Variables

Create `.env` from the template:

```powershell
copy .env.example .env
```

**`.env.example`** (all variables documented; values are defaults/descriptions):

```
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
ALLOWED_HOSTS="localhost 127.0.0.1"

# --- LLM Provider (Milestone 3) ---
# LLM_PROVIDER="openai"
# OPENAI_API_KEY=""
# LLM_MODEL="gpt-4o-mini"
# LLM_BASE_URL="https://api.openai.com/v1"

# --- Development ---
DEBUG="true"
ENVIRONMENT="development"
```

**Production .env Example**:

```
DATABASE_URL="postgresql://user:pw@host/db"
JWT_SECRET_KEY="prod-jwt-secret-must-rotate"
SECRET_KEY="prod-fastapi-secret-must-rotate"
RATE_LIMIT_JWT=100
RATE_LIMIT_ASSIGNMENT=60
ENVIRONMENT="production"
DEBUG="false"
```

**Critical Production Settings**:
| Variable | Production Value | Reason |
|----------|------------------|--------|
| `DATABASE_URL` | Must be set | PostgreSQL persistence; without it, in-memory only (safe degradation) |
| `JWT_SECRET_KEY` | Rotated secret, not the prototype default | JWT signature verification; prototype default "alcovia-dev-secret" is not production-grade |
| `SECRET_KEY` | Rotated secret | FastAPI internals; rotate regularly |
| `ENVIRONMENT` | "production" | Affects behavior of some middleware and logging |
| `DEBUG` | "false" | Never expose debug info in production |
| `RATE_LIMIT_JWT` | 100 (or higher) | JWT mode limit per 60s window |
| `RATE_LIMIT_ASSIGNMENT` | 60 | Assignment mode limit per 60s window |

### 4.2 Production Checklist

Before deploying to production:

- [ ] `DATABASE_URL` set to production PostgreSQL connection string
- [ ] `JWT_SECRET_KEY` set to a strong, rotated secret (not "alcovia-dev-secret")
- [ ] `SECRET_KEY` set to a strong, rotated secret
- [ ] `ENVIRONMENT="production"`
- [ ] `DEBUG="false"`
- [ ] `ALLOWED_HOSTS` includes production hostname(s) (not just "localhost 127.0.0.1")
- [ ] Rate limit values appropriate for expected traffic
- [ ] `OPENAI_API_KEY` set if LLM provider = openai
- [ ] `REDIS_URL` set if Redis-backed rate limiting desired
- [ ] `.env` file NOT committed to version control (add to `.gitignore` if creating user-specific env files)
- [ ] Health endpoint verified: `curl http://prod-host:8000/health` returns expected status
- [ ] Backup plan documented (see section 6)
- [ ] Rollback procedure documented (see section 7)

---

## 5. Health Checks

### 5.1 `/health` Endpoint (Planned)

**Note**: The `/health` endpoint is identified as not yet implemented in the current codebase (would require modifying `app/main.py`, which is constrained). This section documents the planned implementation.

**Planned Implementation** in `app/main.py` (would add):

```python
@app.get("/health")
def health_check():
    """Health check endpoint for orchestration and load balancers."""
    status = {"status": "healthy", "checks": {}}
    
    # Check PostgreSQL if configured
    if _DATABASE_URL:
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
    
    # LLM provider
    status["checks"]["llm"] = "openai" if os.getenv("OPENAI_API_KEY") else "local placeholder"
    
    # Rate limiter
    status["checks"]["rate_limiter"] = "active"
    
    if status["status"] == "healthy":
        return JSONResponse(status, status_code=200)
    else:
        return JSONResponse(status, status_code=200)  # or 503
```

**Orchestration Usage** (Kubernetes, Docker Swarm, etc.):
- `curl http://host:8000/health` → returns `{"status": "healthy", "checks": {...}}`
- Load balancer can route based on health status
- `docker inspect` can read health status

**When `/health` is implemented**, add to Docker Compose health check:

```yaml
services:
  app:
    ...
    healthcheck:
      test: ["CMD", "curl", "-f", "http://127.0.0.1:8000/health"]
      interval: 30s; timeout: 10s; retries: 3
```

### 5.2 Readiness Checklist

Before declaring the service "ready":

- [ ] `python -m pytest tests -q` → 86 passed (inside Docker) or locally
- [ ] `/health` endpoint returns `{"status": "healthy", ...}` (when implemented)
- [ ] Database connectivity verified (POSTGRES_URL test query)
- [ ] JWT secret configured (no "alcovia-dev-secret" in production)
- [ ] Rate limiter initialized (in-memory or Redis)
- [ ] LLM provider configured (openai key or local placeholder)
- [ ] No PII leakage in any response (probed via automated checks)
- [ ] Error envelope shape consistent across all tested tools

---

## 6. Backup and Recovery

### 6.1 Backup Strategy

**Recommended** for production PostgreSQL deployments:

| Frequency | Method | Retention |
|-----------|--------|-----------|
| Daily | `pg_dump -U alcovia_user -d alcovia > backup_$(date +%Y%m%d).sql` | 7 days rotating |
| Weekly | `pg_dump -U alcovia_user -d alcovia --format=custom > backup_weekly_$(date +%Y%W).sql` | 4 weeks |
| Monthly | Full schema + data dump | 12 months |

**Backup Command** (run on host with `psql` access):

```powershell
# Daily backup
pg_dump -U alcovia_user -d alcovia > backup_%date:~DD%.sql

# Example: pg_dump -U alcovia_user -d alcovia > backup_20261217.sql
```

**Docker Volume Snapshots** (if using docker-compose.yml's `pg_data` volume):
- Host-level: snapshot the volume directory or use Docker's volume backup
- `docker cp alcovia-postgres:/var/lib/postgresql/data ./pg_data_backup/`
- Or use PostgreSQL physical replication / WAL archiving

### 6.2 Restore Procedure

**Restore from SQL dump**:

```powershell
# Restore backup
psql -U alcovia_user -d alcovia < backup_20261217.sql
```

**Restore from Docker volume backup**:

```powershell
# Stop the app service (preserves pg_data volume)
docker compose stop app

# Restore from backup directory
docker cp ./pg_data_backup/* alcovia-postgres:/var/lib/postgresql/data/

# Restart services
docker compose up -d
```

### 6.3 Point-in-Time Recovery (PITR)

**For production deployments requiring PITR**:

1. Enable WAL archiving in PostgreSQL config:
   - `wal_level = 'replica'` (or `logical` for logical replication)
   - `archive_mode = on`
   - `archive_command = 'cp %p /var/lib/postgresql/archive/%f'`
   - `wal_keep_segments = 64`

2. Configure archive command in Dockerfile or entrypoint:
   - Add `archive_command` to postgresql.conf
   - Mount a host directory as `/var/lib/postgresql/archive`

3. Take base backup and restore:

```powershell
# Base backup (pg_basebackup)
pg_basebackup -U alcovia_user -D /var/lib/postgresql/base_backup -P -Xs

# Restore to point-in-time
pg_restore -U alcovia_user -d alcovia --target-time="2026-12-15 00:00:00" /var/lib/postgresql/base_backup/backup.dump
```

### 6.4 Backup Verification

**Test restore quarterly**:

```powershell
# Restore to a test database
pg_dump -U alcovia_user -d alcovia > /tmp/test_backup.sql
psql -U alcovia_user -d test_db < /tmp/test_backup.sql

# Verify data integrity
psql -U alcovia_user -d test_db -c "SELECT count(*) FROM students; SELECT count(*) FROM sessions;"
# Should match production counts: 15 students, 69 sessions (after dedup)
```

---

## 7. Rollback Procedure

### 7.1 Rollback Scenarios

| Scenario | Rollback Method |
|----------|----------------|
| Bad code deploy | `git checkout <previous_commit>` + `docker compose up -d` |
| Bad database migration | `alembic downgrade base` + data restoration from backup |
| Configuration error | `git checkout <previous_commit>` + `docker compose up -d` (recreates config) |
| LLM provider issue | `set LLM_PROVIDER=local` or remove `OPENAI_API_KEY` |
| Rate limit misconfiguration | Adjust `RATE_LIMIT_JWT` / `RATE_LIMIT_ASSIGNMENT` in `.env` |

### 7.2 Code Rollback Steps

```powershell
# 1. Return to previous commit
git checkout <previous_commit_hash>

# 2. Rebuild and restart Docker
docker compose down
docker compose build --no-cache
docker compose up -d

# 3. Verify tests pass
docker exec alcovia-app python -m pytest tests -q
# Should produce: 86 passed in ~3s

# 3. Smoke test the API
curl -X GET "http://127.0.0.1:8000/tools"
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'
```

### 7.3 Database Rollback Steps

```powershell
# 1. Downgrade Alembic migration (if schema migration caused issue)
alembic downgrade base  # drops all tables

# 2. Restore from backup
psql -U alcovia_user -d alcovia < backup_20261217.sql

# 3. Re-apply migrations (after fix)
alembic upgrade head

# 3. Verify tests pass
docker exec alcovia-app python -m pytest tests -q
# Should produce: 86 passed in ~3s
```

### 7.3 Configuration Rollback Steps

```powershell
# 1. Restore .env from git
git checkout .env

# 2. Restart services
docker compose down && docker compose up -d

# 3. Verify
docker exec alcovia-app python -m pytest tests -q
```

---

## 8. Monitoring and Metrics

### 8.1 Basic Metrics (Built-In)

**Currently Tracked** (via middleware in planned `app/main.py` additions):

| Metric | Description | Exposure |
|--------|-------------|----------|
| Request count | Total HTTP requests received | Header `X-Request-Count` (planned) |
| Response time | Per-request duration in ms | Header `X-Request-Time` (planned) |
| Error count | Requests with status >= 400 | Header `X-Error-Count` (planned) |

**Would add** (Phase 2):
```python
# In app/main.py middleware
request_count = 0
request_times = []
request_errors = 0

@app.middleware("http")
async def add_metrics(request, call_next):
    start = time.time()
    response = await call_next(request)
    duration = time.time() - start
    request_count += 1
    request_times.append(duration)
    if response.status_code >= 400:
        request_errors += 1
    if len(request_times) > 1000:
        request_times = request_times[-1000:]
    response.headers["X-Request-Count"] = str(request_count)
    response.headers["X-Request-Time"] = f"{duration:.3f}"
    response.headers["X-Error-Count"] = str(request_errors)
    return response
```

### 8.2 Prometheus Integration (Planned)

**Would add** `prometheus-fastapi-instrumentator`:

```powershell
pip install prometheus-fastapi-instrumentator
```

```python
from prometheus_fastapi_instrumentator import Instrumentator

# In app creation (would go in main.py)
app = FastAPI(title="Alcovia Tools", version="2.0.0")
Instrumentator().instrument(app).expose(app)
```

**Exposes** `/metrics` endpoint with:
- `http_requests_total` (counter by method, path, status)
- `http_request_duration_seconds` (histogram)
- `http_requests_in_progress` (gauge)

### 8.3 Logging Correlation IDs (Planned)

**Would add** request ID middleware + JSON structured logging:

```python
import uuid
import json
import logging
from datetime import datetime

class JSONFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "line": record.lineno,
        }
        if hasattr(record, "request_id"):
            entry["request_id"] = record.request_id
        return json.dumps(entry)

# Setup (would go in module init or main.py startup)
handler = logging.StreamHandler()
handler.setFormatter(JSONFormatter())
logger = logging.getLogger("alcovia")
logger.setLevel(logging.INFO)
logger.addHandler(handler)
logger.propagate = False

# Middleware for request ID (would go in main.py)
@app.middleware("http")
async def add_correlation_id(request, call_next):
    request_id = str(uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    # Add request_id to log record via filter
    return response
```

### 8.3 LLM Token and Cost Tracking (Planned)

**Would track** in `app/llm.py`:

```python
# In OpenAIProvider.generate() after successful API call
if hasattr(result["response"], "usage"):
    usage = result["response"].usage
    cost = (
        (usage.get("prompt_tokens", 0) / 1000) * OPENAI_COST_PER_1K_PROMPT +
        (usage.get("completion_tokens", 0) / 1000) * OPENAI_COST_PER_1K_COMPLETION
    )
    logger.info(f"LLM tokens: prompt={usage.get('prompt_tokens', 0)}, "
               f"completion={usage.get('completion_tokens', 0)}, "
               f"cost=${cost:.4f}")
    # Could also write to a metrics file or Prometheus counter
```

**Cost config** in `.env`:
```
OPENAI_COST_PER_1K_PROMPT=0.001    # gpt-4o-mini prompt price
OPENAI_COST_PER_1K_COMPLETION=0.002  # gpt-4o-mini completion price
```

---

## 9. Troubleshooting

### 9.1 Common Issues

| Symptom | Cause | Fix |
|---------|-------|-----|
| `DATABASE_URL not set` | Expected in dev mode; system uses in-memory store | Leave `DATABASE_URL` unset, or set for PostgreSQL persistence | 
| `rate limit exceeded` | Too many requests (60/min assignment, 100/min JWT) | Wait 60s for window reset; or use JWT mode for higher limit |
| `forbidden` | Unauthorized caller_id/role combination | Verify caller_id matches role in dataset; check authz.py rules |
| `invalid_request` | Missing or malformed arguments | Check required arguments for the specific tool; use sample_calls.json as reference |
| `openai not available` | No `OPENAI_API_KEY` set; LLM provider falls back to local | Set `OPENAI_API_KEY` or `LLM_PROVIDER=local` (default) |
| `postgres could not connect` | `DATABASE_URL` set but wrong connection string; PG not running | Check DATABASE_URL format; ensure PostgreSQL is running | 
| `malformed JSON body` | Request body not valid JSON | Ensure JSON is valid; use `curl ... -d '{"key": "value"}'` syntax |
| `unexpected token` in .env | Invalid syntax in .env file | No spaces around `=`; quotes around values with special chars |
| `Docker compose up -d` fails | Docker not running; port conflicts; missing dependencies | Ensure Docker Desktop is running; check `ports:` don't conflict; `apt-get install gcc` if gcc needed |

### 9.2 Debug Commands

```powershell
# Check if server is running
curl -X GET "http://127.0.0.1:8000/tools"

# Check environment variables
python -c "import os; print('DATABASE_URL:', os.getenv('DATABASE_URL')); print('JWT_SECRET_KEY:', os.getenv('JWT_SECRET_KEY'))"

# Check test suite
python -m pytest tests -q
# 86 passed in ~3s

# Check API health (when /health implemented)
curl http://127.0.0.1:8000/health

# Debug API call
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Test"}}'
```

### 9.3 Getting Help

- **Code review**: Consult the SECURITY_AUDIT.md, PRODUCTION_READINESS_REPORT.md, and ARCHITECTURE.md
- **Test results**: `python -m pytest tests -q` → 86 passed confirms no V1 regressions
- **Documentation**: DEPLOYMENT_GUIDE.md, MILESTONE_2_VERIFICATION.md
- **Issues**: Create a GitHub issue or consult the .github/workflows/ CI configuration

---

## 10. Final Verification Checklist

Before considering the deployment complete:

- [ ] `python -m pytest tests -q` → `86 passed in ~3s`
- [ ] All 8 tools accessible via `curl` or Postman
- [ ] Assignment-mode auth works: `caller_id`/`role` from request body
- [ ] JWT mode functional (if `DATABASE_URL` + `JWT_SECRET_KEY` configured)
- [ ] PII never exposed in any response (probe with `test_protocol.py` logic)
- [ ] Error envelopes consistent: `{ok: false, error: {code, message}}`
- [ ] `/reset` endpoint restores pristine state
- [ ] Data persistence: `populate_from_json()` idempotent (run twice, same results)
- [ ] Docker compose (if used): `docker compose up -d` → services healthy
- [ ] No secrets in git history (verify `git log --all --oneline -- .env` is clean)
- [ ] Backup strategy documented and quarterly restore test scheduled

--- 

**Guide generated**: 2026-12-17  
**Version**: 1.0  
**Branch**: production-v2 (c1ab073)  
**Compatible with**: V1 main at fab447e (86 tests unchanged)