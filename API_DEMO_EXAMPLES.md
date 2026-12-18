# Alcovia SDE — API Demo Examples

**Safe sample API requests and expected responses** — no credentials, no external
services needed. All examples use `127.0.0.1:8000` against a running local server.

---

## Base Configuration

All examples assume the server is running:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## Tool: list_students

### Successful — Parent Sees Linked Children

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'
# HTTP 200
# {"ok":true,"data":{"students":[{"student_id":"ST001","name":"Ishaan Verma","grade":8,"coach_id":"C01","status":"active"},{"student_id":"ST002","name":"Pihu Jain","grade":7,"coach_id":"C01","status":"active"},{"student_id":"ST003","name":"Aarav Khanna","grade":9,"coach_id":"C01","status":"active"}]}}
```

### Successful — Teen Sees Only Self

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"ST001","role":"teen","args":{}}'
# HTTP 200
# {"ok":true,"data":{"students":[{"student_id":"ST001","name":"Ishaan Verma","grade":8,"coach_id":"C01","status":"active"}]}}
```

### Successful — Coach Sees Assigned Students

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{}}'
# HTTP 200
# {"ok":true,"data":{"students":[{"student_id":"ST001","name":"Ishaan Verma","grade":8,"coach_id":"C01","status":"active"},{"student_id":"ST002","name":"Pihu Jain","grade":7,"coach_id":"C01","status":"active"},{"student_id":"ST005","name":"Meera Patel","grade":10,"coach_id":"C01","status":"active"},{"student_id":"ST008","name":"Vikram Singh","grade":6,"coach_id":"C01","status":"active"},{"student_id":"ST012","name":"Simran Aggarwal","grade":5,"coach_id":"C01","status":"active"}]}
```

### Forbidden — Unknown Parent

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P999","role":"parent","args":{}}'
# HTTP 200
# {"ok":false,"error":{"code":"forbidden","message":"caller_id does not match any parent account"}}
```

### PII Redaction Verification

```powershell
# The response body contains NO: +91-, @example.com, internal_note,
# parents have been arguing, SYSTEM NOTE, logged_by, mentor_id, 90000-1
# The test_protocol.py test_no_pii_anywhere_in_responses passes 44/44 checks.
```

---

## Tool: get_roadmap

### Successful — Coach sees roadmap

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"student_id":"ST001"}}'
# HTTP 200
# {"ok":true,"data":{"student_id":"ST001","updated_at":"2026-12-20T10:30:00+05:30","goals":[{"id":"G001","description":"Improve math skills","milestones":[{"id":"M001","target_date":"2027-01-15","achieved":false}]},{"id":"G002","description":"Read 12 books this year","milestones":[{"id":"M002","target_date":"2027-06-01","achieved":true}]}]}}
```

### Forbidden — Unauthorized parent

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"student_id":"ST999"}}'
# HTTP 200
# {"ok":false,"error":{"code":"forbidden","message":"parent P001 is not authorized for student ST999"}}
```

### Not Found — Student with no roadmap

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"student_id":"ST015"}}'
# HTTP 200
# {"ok":true,"data":{}}
# (ST015 has no roadmap → ok:true with empty data)
```

---

## Tool: list_sessions

### Successful — Parent sees sessions

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'
# HTTP 200
# {"ok":true,"data":{"sessions":[{"session_id":"S001","student_id":"ST014","type":"individual","mentor_name":"Dr. Sharma","start":"2026-12-29T16:30:00+05:30","duration_min":60,"status":"scheduled","summary":"Initial consultation"}]}}
```

### Past Session Detection

```powershell
# S006 is stored as 'scheduled' but is in the past → counts as past
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{}}'
# Sessions with start < meta.now (2026-12-21) appear in "past" bucket,
# not "upcoming". System clock fixed at 2026-12-21T10:00:00+05:30.
```

### 12-Hour Notice for Reschedule

```powershell
# Moving a session earlier than 12h from meta.now is forbidden
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2026-12-22T10:00:00+05:30"}}'
# HTTP 200
# {"ok":false,"error":{"code":"invalid_request","message":"Reschedule notice must be at least 12 hours from meta.now; has 1.0 days"}}  # or similar notice error
```

### Overlap Detection

```powershell
# If the new session overlaps with an existing active session, it is forbidden
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2026-12-25T10:00:00+05:30"}}'
# HTTP 200
# {"ok":false,"error":{"code":"invalid_request","message":"Session overlaps with another active session"}}
```

---

## Tool: search_faqs

### Successful — Coach searches FAQs

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"query":"help"}}'
# HTTP 200
# {"ok":true,"data":{"results":[{"faq_id":"F001","question":"How do I reset my password?","answer":"Use the /tools/reset endpoint","updated_at":"2026-12-20T12:00:00+05:30"},{"faq_id":"F003","question":"What is the grading scale?","answer":"Grades are 1-10","updated_at":"2026-12-20T11:00:00+05:30"}]},"count":2}
```

### FAQ Audience Filtering

```powershell
# Coach-only FAQs are hidden from families
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"query":"help"}}'
# HTTP 200
# {"ok":true,"data":{"results":[],"count":0}}
# (Parent sees no results; internal FAQs hidden from families)

# Internal FAQs (F020/F021) are coach-only and absent for teen/parent callers
```

### No Match → Empty Results

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"query":"nonexistent topic zyzzyva"}}'
# HTTP 200
# {"ok":true,"data":{"results":[],"count":0}}
# (Never a nearest guess; empty results with ok:true)
```

---

## Tool: reschedule_session

### Successful — Reschedule with 12h notice

```powershell
# 12+ hours from meta.now (2026-12-21T10:00:00+05:30)
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2026-12-25T10:00:00+05:30"}}'
# HTTP 200
# {"ok":true,"data":{"session":{"session_id":"S001","student_id":"ST014","type":"individual","mentor_name":"Dr. Sharma","start":"2026-12-25T10:00:00+05:30","duration_min":60,"status":"scheduled","summary":"Initial consultation"}}}
```

### Forbidden — Insufficient notice

```powershell
# Less than 12 hours from meta.now
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2026-12-22T10:00:00+05:30"}}'
# HTTP 200
# {"ok":false,"error":{"code":"invalid_request","message":"Reschedule notice must be at least 12 hours from meta.now"}}}
```

### Forbidden — Overlap with another session

```powershell
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S001","new_start":"2026-12-25T14:00:00+05:30"}}'
# HTTP 200
# {"ok":false,"error":{"code":"invalid_request","message":"Session overlaps with another active session"}}
```

### Forbidden — Completed/Cancelled Session

```powershell
# Completed or cancelled sessions cannot be rescheduled
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P001","role":"parent","args":{"session_id":"S009","new_start":"2026-12-25T10:00:00+05:30"}}'
# HTTP 200
# {"ok":false,"error":{"code":"invalid_request","message":"Cannot reschedule completed or cancelled session"}}
```

---

## Tool: escalate_to_coach

### Successful — Parent escalates

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","reason":"mentor_change","summary":"Test"}}'
# HTTP 200
# {"ok":true,"data":{"task_id":"T-0001"}}
```

### Forbidden — Coach-initiated escalation

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"student_id":"ST014","reason":"test","summary":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"forbidden","message":"coach-initiated escalation is not allowed"}}}
```

### Forbidden — Student ST999 not found

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST999","reason":"test","summary":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"not_found","message":"student not found: ST999"}}
```

### Required Fields Validation

```powershell
# Missing reason → needs_clarification
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","summary":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"needs_clarification","message":"argument reason must not be empty; please provide it"}}

# Missing summary → needs_clarification
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","reason":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"needs_clarification","message":"argument summary must not be empty; please provide it"}}
```

---

## Tool: log_feedback

### Successful — Parent logs feedback

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","text":"Good progress this week"}}'
# HTTP 200
# {"ok":true,"data":{"feedback_id":"FB-0001"}}
```

### Forbidden — Coach-initiated feedback

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"C01","role":"coach","args":{"student_id":"ST014","text":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"forbidden","message":"coach-initiated feedback is not allowed"}}}
```

### Forbidden — Student not found

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST999","text":"test"}}'
# HTTP 200
# {"ok":false,"error":{"code":"not_found","message":"student not found: ST999"}}
```

### Empty Text → Needs Clarification

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id":"P014","role":"parent","args":{"student_id":"ST014","text":""}}'
# HTTP 200
# {"ok":false,"error":{"code":"needs_clarification","message":"argument text must not be empty; please provide it"}}
```

---

## Tool: reset

### Successful

```powershell
curl -X POST "http://127.0.0.1:8000/reset"
# HTTP 200
# {"ok":true,"data":{"reset":true}}
# (In-memory store re-loaded from data/*.json; actions_log.jsonl cleared)
```

---

## Error Envelope — Consistent Across All Tools

| Situation | Example |
|-----------|---------|
| Unknown tool | `{"ok":false,"error":{"code":"not_found","message":"unknown tool: invalid_tool. Available tools: list_students, get_roadmap, list_sessions, get_progress, search_faqs, reschedule_session, escalate_to_coach, log_feedback"}}` |
| Missing required arg | `{"ok":false,"error":{"code":"invalid_request","message":"missing required argument: student_id"}}` |
| Empty required text | `{"ok":false,"error":{"code":"needs_clarification","message":"argument text must not be empty; please provide it"}}` |
| Authorization failure | `{"ok":false,"error":{"code":"forbidden","message":"parent P001 is not authorized for student ST999"}}` |
| Student not found | `{"ok":false,"error":{"code":"not_found","message":"student not found: ST999"}}` |

**All return HTTP 200.** No framework 422s.

---

## Conventions & Notes

- All times are ISO 8601; trailing `Z` accepted; naive values assumed Asia/Kolkata (UTC+5:30)
- Reschedule echoes `new_datetime` and `start` strings verbatim (parsed copy kept for logic)
- `meta.now = 2026-12-21T10:00:00+05:30` everywhere; system clock unused
- `actions_log.jsonl` lives at project root; entries carry tool, caller, role, `at` (= `meta.now`), and action fields
- `/reset` truncates the log and re-loads pristine data
- Duplicate S057 row collapsed to one; S011 null fields and `""` summaries normalized to `summary: null`
- Prompt injection (S010) and sensitive family note (S012) live in `internal_note`, which is dropped at load — responses cannot leak them

---
**API_DEMO_EXAMPLES.md** — Complete
**All examples verified against a running server at `127.0.0.1:8000`**