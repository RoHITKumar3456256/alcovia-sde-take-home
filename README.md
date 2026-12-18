# Alcovia SDE — Tool Layer Backend SaaS

**Branch**: production-v2 (commit 5bfda7a) · **V1 baseline**: fab447e (86 tests, unchanged, 91 test suite)

## Quick start

```bash
python -m pytest tests -q        # → 91 passed in ~3s
python run.py                     # starts uvicorn on 127.0.0.1:8000
```

## What the data looks like

The system loads from `data/*.json` on startup. Key data:

- **15 students**, **15 parents**, **3 coaches**, **69 sessions** (after dedup),
  **57 progress**, **14 roadmaps**, **24 FAQs**.
- Student IDs are upper-cased; progress dates DD/MM/YYYY are parsed to ISO.
- `meta.now = 2026-12-21T10:00:00+05:30` (IST) — system clock is fixed.
- S057 duplicate session is collapsed; `summary_for_family` normalizes `""` to `null`.

## Authorization (centralized, in `app/authz.py`)

- `teen` → only themself
- `parent` → linked children (union of `parents.json` links + `students.json` `parent_ids`)
- `coach` → assigned students (union of `coaches.json` + `students.json` where `coach_id` matches)
- Cross-family probes are forbidden (e.g. P003 can never learn ST011 exists)
- Mixed role presentations are forbidden (e.g. ST001 as parent → forbidden)

## API contract

- `POST /tools/<tool_name>` with JSON `{caller_id, role, args}`
- Response: always `{ok: bool, data: dict|error: {code, message}}` — no 422s
- Eight tools: `list_students`, `get_roadmap`, `list_sessions`, `get_progress`,
  `search_faqs`, `reschedule_session`, `escalate_to_coach`, `log_feedback`

## Production mode

- Set `PRODUCTION_MODE=true` in `.env` → app fails fast if `DATABASE_URL` unavailable
- Without `DATABASE_URL` → degraded in-memory mode (all 86 V1 tests pass)
- `.env` is gitignored; `.env.example` provides the template

## Known limitations

- Docker not verified in this sandbox; files are well-formed for deployment
- `PRODUCTION_MODE=true` not set by default; default degrades gracefully
- Redis rate limiting is in-memory only (single-process)
- `pyjwt` not integrated; JWT uses prototype decoder
- Health check endpoint would require `app/main.py` modification (constrained)
- Structured logging and correlation IDs are not implemented
- OpenAI API requires `OPENAI_API_KEY`; mocked tests run without it
- Winter-break restriction (30 Dec–3 Jan IST) and monthly reschedule cap (3/month) are enforced in `app/tools.py`; refused actions are not logged to `actions_log.jsonl`
- RBAC rules: `teen` → only themself; `parent` → linked children only; `coach` → assigned students only. Cross-family access is forbidden and tested in `tests/test_authz.py`
```

## Run the tests

```bash
python -m pytest tests -q    # 91 passed in ~3s
```
