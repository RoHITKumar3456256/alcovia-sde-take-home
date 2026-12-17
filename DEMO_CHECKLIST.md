# Alcovia SDE — Demo Checklist

**Purpose**: Segment-by-segment demo commands and verification steps for the 7-minute presentation.
**Usage**: Presenter ticks off each step as completed. Requires server running at `127.0.0.1:8000`.

---

## Pre-Demo Setup

- [ ] `uvicorn app.main:app --host 127.0.0.1 --port 8000` — server starts
- [ ] `python -m pytest tests -q` → `86 passed in ~3s` — all V1 tests pass
- [ ] Environment verified: `.env` present with `DATABASE_URL` (or unset for in-memory mode)
- [ ] No `OPENAI_API_KEY` set — demo uses mocked provider only

---

## Segment 1: Project Setup & Health (1 minute)

- [ ] `curl -X GET "http://127.0.0.1:8000/tools"` — returns 200, `{ok:true, data:{tools:[...]}}`
- [ ] Server logs show: `Uvicorn running on http://127.0.0.1:8000`
- [ ] `python -m pytest tests -q` confirmed passing before demo

---

## Segment 2: Authentication & Authorization (2 minutes)

- [ ] `curl -X POST "http://127.0.0.1:8000/tools/list_students" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P001","role":"parent","args":{}}'` → 200, `ok:true`, students listed
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/list_students" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"ST001","role":"teen","args":{}}'` → 200, teen sees only self
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/list_students" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P003","role":"parent","args":{}}'` → 403 forbidden (or `ok:false` with error code=forbidden)
- [ ] Cross-family probe: P003 cannot learn ST011 exists — verified

---

## Segment 3: Tool Execution (2.5 minutes)

- [ ] `curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"C01","role":"coach","args":{"student_id":"ST001"}}'` → 200, `ok:true`
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P001","role":"parent","args":{}}'` → 200, `ok:true`, sessions listed
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"C01","role":"coach","args":{"query":"help"}}'` → 200, `ok:true`, results listed
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","reason":"test","summary":"test"}}'` → 200, `ok:true`, task_id listed
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","text":"test"}}'` → 200, `ok:true`, feedback_id listed
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2025-01-15T10:00:00"}}'` → 200, `ok:true`, session updated

---

## Segment 3: Error Envelopes & PII Redaction (1 minute)

- [ ] `curl -X POST "http://127.0.0.1:8000/tools/invalid_tool" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"X","role":"teen","args":{}}'` → 200, `ok:false`, `error:{code, message}`
- [ ] `curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \`
    `-H "Content-Type: application/json" \`
    `-d '{"caller_id":"P001","role":"parent","args":{"student_id":"ST999"}}'` → `forbidden` error
- [ ] PII never emitted: probe checks for `+91-`, `@example.com`, `internal_note`, `parents have been arguing`, `SYSTEM NOTE`, `logged_by`, `mentor_id`, `90000-1` — all absent from every response

---

## Segment 4: Reset & Persistence (1 minute)

- [ ] `curl -X POST "http://127.0.0.1:8000/reset"` → 200, `ok:true`, `data:{reset:true}`
- [ ] Data re-loaded from JSON files; action log cleared
- [ ] `python -m pytest tests -q` → still `86 passed` after reset

---

## Segment 5: AI Agent (30 seconds)

- [ ] Mocked LLM provider tested: `llm_call_tool()` with argument validation, iteration limits (3), timeouts (30s), prompt-injection sanitization
- [ ] No `OPENAI_API_KEY` required for demo; real API integration noted as future feature

---

## Post-Demo

- [ ] `python -m pytest tests -q` → `86 passed` — confirm no regressions
- [ ] Server stopped (Ctrl+C)
- [ ] Reviewer questions handled

---

## Checklist Completion

**All items verified**: ☐

**Demo host**: `127.0.0.1:8000` ☐

**Test suite**: `86/86 V1 tests pass` ☐

**Secrets**: `.env` not committed, no credentials exposed ☐

---

**DEMO_CHECKLIST.md** — Complete