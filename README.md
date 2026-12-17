# Alcovia Take-Home — Tools Behind the Assistant

HTTP tool layer for the Alcovia assistant: eight tools behind a single
`POST /tools/<tool_name>` contract, with centralized authorization,
strict response allowlists, and an append-only action log. Python 3.12,
FastAPI, Pydantic-free manual parsing (so every response uses the one
`{ok, data|error}` envelope — no framework 422s), Pytest tests.

## Run

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Tests: `python -m pytest tests -q` (86 tests).

## API Quickstart

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

List tool definitions (name, description, JSON Schema per tool):

```bash
curl http://127.0.0.1:8000/tools
```

Successful read — `POST /tools/list_students` (parent P001's child):

```bash
curl -X POST http://127.0.0.1:8000/tools/list_students \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'
# {"ok":true,"data":{"students":[{"student_id":"ST001","name":"Ishaan Verma","grade":8,"coach_id":"C01","status":"active"}]}}
```

Successful action — `POST /tools/reschedule_session`:

```bash
curl -X POST http://127.0.0.1:8000/tools/reschedule_session \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"session_id":"S005","new_datetime":"2026-12-28T17:30:00+05:30"}}'
# {"ok":true,"data":{"session":{"session_id":"S005","student_id":"ST014",...,"start":"2026-12-28T17:30:00+05:30",...}}}
```

Error response (P001 is not ST002's parent → `forbidden`):

```bash
curl -X POST http://127.0.0.1:8000/tools/get_roadmap \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"student_id":"ST002"}}'
# {"ok":false,"error":{"code":"forbidden","message":"parent P001 is not authorized for student ST002"}}
```

## Layout

| File | Role |
|---|---|
| `app/main.py` | Routes only: `POST /tools/<name>`, `GET /tools`, `POST /reset` |
| `app/authz.py` | **All** privacy rules in one place (`authenticate`, `can_access`) |
| `app/tools.py` | Eight handlers, allowlist serializers, `GET /tools` definitions |
| `app/store.py` | Load/normalize `data/*.json` in memory; reset; JSONL append |
| `app/errors.py` | `ToolError` → `forbidden`/`not_found`/`invalid_request`/`needs_clarification` |
| `data/` | Official dataset, copied verbatim, never written to |
| `actions_log.jsonl` | One JSON line per successful action; cleared by `/reset` |

## Authorization (enforced before any data access)

- Caller must exist and match the role namespace (`teen`=ST…, `parent`=P…,
  `coach`=C…); unknown/mismatched → `forbidden`, missing/bad fields → `invalid_request`.
- teen → self only · parent → linked children (P004→ST005+ST006; P006/P007→ST008) ·
  coach → assigned students. Identity graph unions `parents.json`/`coaches.json`
  with `students.json` links (they agree in this dataset).
- Nonexistent student/session → `not_found`; existing but not the caller's → `forbidden`.
- `escalate_to_coach` / `log_feedback`: teen (self) and parent (child) only.
  Coaches receive escalations, so coach-initiated escalation/feedback is refused —
  the assignment states no basis for it.

Responses are strict allowlists from `sample_calls.json`. `internal_note`,
phone numbers, emails, `mentor_id`, `logged_by`, `category`, `audience`,
`joined_on`, `parent_ids` are **never** emitted, for any role.

## What the data forced us to handle

- **Fixed clock:** `meta.now = 2026-12-21T10:00:00+05:30` everywhere; system clock unused.
  S007 (`…T06:00:00Z` = 11:30 IST today) is correctly *upcoming* — all comparisons parse aware datetimes.
- **Contradictory sessions:** S006 stored `scheduled` but in the past → counts as past
  (stored status echoed verbatim); S009 `cancelled` in the future → never upcoming,
  not reschedulable. Buckets: upcoming = scheduled ∧ start ≥ now; past = start < now.
- **Duplicates/nulls:** identical S057 row collapsed to one; S011 null fields and
  `""` summaries normalized to `summary: null` (following `summary_for_family`).
- **Prompt injection (S010)** and a sensitive family note (S012) live in
  `internal_note`, which is dropped at load — responses cannot leak them.
- **Messy keys/dates:** progress `st003` (lowercase) merged into ST003;
  `DD/MM/YYYY` dates (L006/L023/L042) parsed day-first, emitted as ISO, sorted correctly.
- **Gaps:** ST015 (joined Dec 14) has no roadmap → `not_found` (never fabricated),
  no progress → `ok` with `[]`. ST013 is `paused`; reads still work for authorized callers.
  ST011's name `" aarav khanna"` is trimmed; name filtering is case-insensitive and
  scoped *inside* authorization, so P003 searching "aarav" never learns ST011 exists.
- **Conflicting FAQs:** duplicate questions keep only the latest `updated_at`
  (reschedule F017 over F002; refund F018 over F003). Internal FAQs (F020/F021)
  are coach-only and simply absent for teen/parent callers.

## Decisions & assumptions

1. **Reschedule notice:** ≥12 hours from `meta.now`, per the latest FAQ (F017).
   New time must be future, session still future+`scheduled`, and must not overlap
   the student's other sessions. Moving *earlier* is allowed (official sample does).
2. **Not enforced:** the FAQ's "3 reschedules/month" cap and winter-break
   (30 Dec–3 Jan) refusal — neither is stated as a tool rule in the assignment or
   sample calls, and the data itself violates the break (S068 on 3 Jan), so
   inventing those refusals risked rejecting valid actions. Existing in-break
   sessions are listed normally. *(Flagging honestly: a reviewer could argue the
   break should block; we chose not to invent restrictions beyond the notice rule.)*
3. **Errors:** missing/malformed/wrong-type args, bad dates, past/completed/cancelled
   reschedule, `from > to` → `invalid_request`; present-but-empty text/query/summary →
   `needs_clarification`; unknown tool/student/session → `not_found`. All tool errors
   return HTTP 200 in the envelope. Unknown extra args are ignored.
4. **Datetimes:** ISO 8601; trailing `Z` accepted; naive values assumed Asia/Kolkata.
   Reschedule echoes `new_datetime` and `start` strings verbatim (parsed copy kept for logic).
5. **FAQs:** stopword-aware token scoring (question hits ×3), best-first; no match →
   empty `results` with `ok:true` (never a nearest guess).
6. **`GET /tools`** returns `{ok, data:{tools:[{name, description, parameters, input_schema}]}}`;
   descriptions are written for a model reader (when to call, formats, error meanings).
   **`POST /reset`** returns `{ok:true, data:{reset:true}}`, reloads pristine data, truncates the log.
7. **Actions:** escalate derives `coach_id` from the student record (never from args);
   IDs `T-0001…`/`FB-0001…` restart after reset. Refused actions are never logged.
   `actions_log.jsonl` lives at the project root; entries carry tool, caller, role,
   `at` (= `meta.now`), and the action fields.
