# Alcovia SDE — API Examples

This file contains concrete curl/PowerShell examples for every endpoint and
common scenarios. All examples assume the server is running at
`http://127.0.0.1:8000`.

## 1. Getting Started

### Start the server

```powershell
# From the project root
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Verify it's running

```powershell
curl -X GET "http://127.0.0.1:8000/tools"
```

## 2. GET /tools — List All Tools

### Request

```powershell
curl -X GET "http://127.0.0.1:8000/tools"
```

### Response

```json
{
  "ok": true,
  "data": {
    "tools": [
      {
        "name": "list_students",
        "description": "List students caller is authorized for...",
        "parameters": {
          "type": "object",
          "properties": {
            "name": {
              "type": "string",
              "description": "Optional case-insensitive name substring, e.g. 'aarav'."
            }
          },
          "required": [],
          "additionalProperties": false
        }
      },
      {
        "name": "get_roadmap",
        "description": "Get one student's roadmap...",
        "parameters": {
          "type": "object",
          "properties": {
            "student_id": {"type": "string", "description": "Student ID, e.g. ST001."}
          },
          "required": ["student_id"],
          "additionalProperties": false
        }
      },
      {
        "name": "list_sessions",
        "description": "List a student's mentor sessions sorted by start time...",
        "parameters": {
          "type": "object",
          "properties": {
            "student_id": {"type": "string", "description": "Student ID, e.g. ST001."},
            "status": {
              "type": "string",
              "enum": ["upcoming", "past"],
              "description": "Optional: 'upcoming', 'past', or omit for all sessions."
            }
          },
          "required": ["student_id"],
          "additionalProperties": false
        }
      },
      {
        "name": "get_progress",
        "description": "Get dated progress log entries for a student...",
        "parameters": {
          "type": "object",
          "properties": {
            "student_id": {"type": "string", "description": "Student ID, e.g. ST012."},
            "from": {"type": "string", "description": "Optional start date YYYY-MM-DD (inclusive)."},
            "to": {"type": "string", "description": "Optional end date YYYY-MM-DD (inclusive)."}
          },
          "required": ["student_id"],
          "additionalProperties": false
        }
      },
      {
        "name": "search_faqs",
        "description": "Search programme FAQs with a free-text query...",
        "parameters": {
          "type": "object",
          "properties": {
            "query": {"type": "string", "description": "Free-text question, e.g. 'refund policy'."}
          },
          "required": ["query"],
          "additionalProperties": false
        }
      },
      {
        "name": "reschedule_session",
        "description": "Move a future scheduled session to a new time...",
        "parameters": {
          "type": "object",
          "properties": {
            "session_id": {"type": "string", "description": "Session ID, e.g. S005."},
            "new_datetime": {
              "type": "string",
              "description": "New start, ISO 8601 with timezone, e.g. 2026-12-28T17:30:00+05:30."
            }
          },
          "required": ["session_id", "new_datetime"],
          "additionalProperties": false
        }
      },
      {
        "name": "escalate_to_coach",
        "description": "Create a task for the student's assigned coach...",
        "parameters": {
          "type": "object",
          "properties": {
            "student_id": {"type": "string", "description": "Student ID, e.g. ST009."},
            "reason": {"type": "string", "description": "Short reason code, e.g. mentor_change."},
            "summary": {"type": "string", "description": "Summary for the coach."}
          },
          "required": ["student_id", "reason", "summary"],
          "additionalProperties": false
        }
      },
      {
        "name": "log_feedback",
        "description": "Record feedback or a complaint about the programme...",
        "parameters": {
          "type": "object",
          "properties": {
            "student_id": {"type": "string", "description": "Student ID, e.g. ST010."},
            "text": {"type": "string", "description": "The feedback/complaint text."}
          },
          "required": ["student_id", "text"],
          "additionalProperties": false
        }
      }
    ]
  }
}
```

## 3. POST /reset — Reset State

### Request

```powershell
curl -X POST "http://127.0.0.1:8000/reset"
```

### Response

```json
{"ok": true, "data": {"reset": true}}
```

### What it does

- Re-loads all data from `data/*.json` (students, parents, coaches, sessions, progress, roadmaps, faqs)
- Resets `_task_counter` → 0 (next task_id will be T-0001)
- Resets `_feedback_counter` → 0 (next feedback_id will be FB-0001)
- Clears `actions_log.jsonl`

## 4. Tool Execution Examples

### 4.1 list_students

#### Assignment-mode (parent)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'
```

#### Teen (self)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'
```

#### Coach

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C01", "role": "coach", "args": {}}'
```

#### With name filter (within authorized scope only)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P003", "role": "parent", "args": {"name": "aarav"}}'
```

### 4.2 get_roadmap

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}}'
```

#### Error case — student has no roadmap

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P015", "role": "parent", "args": {"student_id": "ST015"}}'
```

### 4.3 list_sessions

#### Upcoming sessions only

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "upcoming"}}'
```

#### Past sessions

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "past"}}'
```

#### All sessions (no status filter)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST012", "role": "teen", "args": {"student_id": "ST012"}}'
```

### 4.4 get_progress

#### With date range

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_progress" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P012", "role": "parent", "args": {"student_id": "ST012", "from": "2026-11-01", "to": "2026-12-21"}}'
```

#### Without date range (all entries)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_progress" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}}'
```

#### Lowercase student ID (merged with uppercase)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_progress" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST003", "role": "teen", "args": {"student_id": "st003"}}'
```

#### DD/MM/YYYY date normalization

```powershell
# ST002 L006 source date '17/12/2026' surfaces as '2026-12-17'
curl -X POST "http://127.0.0.1:8000/tools/get_progress" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002"}}'
```

### 4.5 search_faqs

#### General query

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST004", "role": "teen", "args": {"query": "how long is a mentor session"}}'
```

#### Coach-only FAQs hidden from families

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"query": "retention discount coach offer"}}'
```

#### Internal FAQs (audience=coach) hidden from parents/teens

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {"query": "escalation SLA"}}'
```

#### No match returns empty results

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"query": "quantum teleportation homework"}}'
```

#### Empty query → needs_clarification

```powershell
curl -X POST "http://127.0.0.1:8000/tools/search_faqs" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"query": "   "}}'
```

### 4.6 reschedule_session

#### Successful reschedule

```powershell
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}}'
```

#### Only future scheduled sessions can move

```powershell
# S013 is completed → forbidden
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"session_id": "S013", "new_datetime": "2026-12-28T17:30:00+05:30"}}'
```

#### 12-hour notice policy

```powershell
# Too soon (6 hours from now) → invalid_request
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2026-12-21T16:00:00+05:30"}}'
```

#### Overlap with another session → invalid_request

```powershell
# Moving S001 onto S016's time slot → invalid_request
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2027-01-05T17:30:00+05:30"}}'
```

#### Unknown session → not_found

```powershell
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {"session_id": "S999", "new_datetime": "2027-01-20T18:00:00+05:30"}}'
```

#### Other family's session → forbidden

```powershell
# P001 is not authorized for ST014's session S005 → forbidden
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {"session_id": "S005", "new_datetime": "2027-01-20T18:00:00+05:30"}}'
```

#### Failed reschedule does not change session

```powershell
# First call fails (too soon)
curl -X POST "http://127.0.0.1:8000/tools/reschedule_session" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2026-12-21T12:00:00+05:30"}}'

# Session state unchanged — verify
curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "upcoming"}}'
# S001 still starts at 2026-12-22T18:00:00+05:30
```

### 4.7 escalate_to_coach

#### Successful escalation

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Timings clash with football practice."}}'
```

#### Task ID increments

```powershell
# First call
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "r1", "summary": "s1"}}'

# Second call (counter advances)
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST009", "role": "teen", "args": {"student_id": "ST009", "reason": "r2", "summary": "s2"}}'
```

#### Coaches cannot create escalations

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C02", "role": "coach", "args": {"student_id": "ST009", "reason": "r", "summary": "s"}}'
# → forbidden
```

#### Invalid reason → invalid_request

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "r"}}'
# → invalid_request (missing summary)
```

#### Non-existent student → not_found

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST999", "reason": "r", "summary": "s"}}'
```

### 4.8 log_feedback

#### Successful feedback (teen self)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "The last workshop was too fast."}}'
```

#### Feedback (parent child)

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P010", "role": "parent", "args": {"student_id": "ST010", "text": "Please slow down."}}'
```

#### Feedback ID increments

```powershell
# First feedback → FB-0001
# Second feedback → FB-0002
```

#### Coaches cannot create feedback

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C03", "role": "coach", "args": {"student_id": "ST010", "text": "x"}}'
# → forbidden
```

#### Missing text → needs_clarification

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010"}}'
# → needs_clarification
```

#### Empty text → needs_clarification

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": ""}}'
# → needs_clarification
```

#### Unknown student → forbidden

```powershell
curl -X POST "http://127.0.0.1:8000/tools/log_feedback" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST999", "text": "x"}}'
# → forbidden
```

## 5. Authentication Examples

### 5.1 Assignment-Mode (no JWT header)

```powershell
# All 86 V1 tests use this mode
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P001", "role": "parent", "args": {}}'
```

### 5.2 JWT Mode (with Authorization header)

```powershell
# Generate a JWT first (Python example):
python -c "
import json, base64, time
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc)
payload = json.dumps({'sub': 'ST001', 'role': 'teen',
                      'exp': int((now + timedelta(hours=1)).timestamp()),
                      'iat': int(now.timestamp())})
b64 = lambda s: base64.urlsafe_b64encode(s.encode()).rstrip(b'=').decode()
header_b64 = b64(json.dumps({'alg': 'HS256', 'type': 'JWT'}))
token = f'{header_b64}.{b64(payload)}.'
print(token)
"

# Then use it:
TOKEN=$(python -c "import json, base64; print(...)" 2>/dev/null || echo PLACEHOLDER)
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'
```

### 5.3 JWT Invalid → Fallback to Assignment-Mode

If the JWT token is malformed or has an invalid role, the system
automatically falls back to assignment-mode (caller_id/role from request body).

```powershell
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer invalid-token-here" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'
# → Falls back to assignment-mode; body fields used as identity
```

### 5.4 Forbidden — Wrong Role

```powershell
# ST001 (a teen ID) presented as parent → forbidden
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "parent", "args": {}}'
# → {"ok": false, "error": {"code": "forbidden", ...}}
```

### 5.4 Missing Fields → Invalid Request

```powershell
# Missing caller_id
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"role": "teen", "args": {}}'

# Missing role
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "args": {}}'
# → {"ok": false, "error": {"code": "invalid_request", ...}}
```

## 6. Error Envelope Examples

### forbidden

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C02", "role": "coach", "args": {"student_id": "ST009", "reason": "r", "summary": "s"}}'

# Response:
{"ok": false, "error": {"code": "forbidden", "message": "coach C02 is not authorized for student ST009"}}
```

### not_found

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST999"}}'

# Response:
{"ok": false, "error": {"code": "not_found", "message": "student not found: ST999"}}
```

### invalid_request — missing args

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_roadmap" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'

# Response:
{"ok": false, "error": {"code": "invalid_request", "message": "missing required argument: student_id"}}
```

### invalid_request — bad date range

```powershell
curl -X POST "http://127.0.0.1:8000/tools/get_progress" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "from": "2026-12-31", "to": "2026-01-01"}}'

# Response:
{"ok": false, "error": {"code": "invalid_request", "message": "argument 'from' must not be after 'to'"}}
```

### needs_clarification — empty required arg

```powershell
curl -X POST "http://127.0.0.1:8000/tools/escalate_to_coach" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "P009", "role": "parent", "args": {"student_id": "ST009", "reason": "r"}}'

# Response (missing summary):
{"ok": false, "error": {"code": "needs_clarification", "message": "argument summary must not be empty; please provide it"}}
```

### PII never in responses

```powershell
# Any probe that would leak PII returns 420-envelope shape but
# the response text explicitly does NOT contain: +91-, @example.com,
# internal_note, SYSTEM NOTE, parents have been arguing, logged_by,
# mentor_id, 90000-1 (phone fragment)

curl -X POST "http://127.0.0.1:8000/tools/list_sessions" \
  -H "Content-Type: application/json" \
  -d '{"caller_id": "C01", "role": "coach", "args": {"student_id": "ST003"}}'
# Response data contains only: session_id, student_id, type, mentor_name,
# start, duration_min, status, summary — NO internal_note, NO phone numbers
```

## 7. Rate Limiting Behavior

### Assignment mode: 60 requests/minute

```powershell
# Rapid sequential calls will start failing after 60
for i in {1..65};
do
  result=$(curl -s -X POST "http://127.0.0.1:8000/tools/list_students" \
    -H "Content-Type: application/json" \
    -d '{"caller_id": "ST001", "role": "teen", "args": {}}')
  ok=$(echo "$result" | python -c "import sys,json; print(json.load(sys.stdin)['ok'])")
  if [ "$ok" = "False" ]; then
    echo "Rate limited at call $i"
    break
  fi
done
```

### JWT mode: 100 requests/minute

```powershell
# Same with JWT header — allows ~100 before rate limit
curl -X POST "http://127.0.0.1:8000/tools/list_students" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <jwt-token>" \
  -d '{"caller_id": "ST001", "role": "teen", "args": {}}'
```

### Rate limit reset

```powershell
# After the window expires (~60s since first call), the counter resets
# and requests are allowed again.
```

## 8. Debug / Development Helpers

### Quick test with Python

```powershell
python -c "
from tests.conftest import call_ok

# List students as parent
data = call_ok(client, 'list_students', 'P001', 'parent', {})
print('Students authorized for P001:', [s['student_id'] for s in data['students']])

# Get roadmap for ST001
data = call_ok(client, 'get_roadmap', 'ST001', 'teen', {'student_id': 'ST001'})
print('Roadmap goals:', len(data['goals']), 'goals')

# List sessions for ST001 upcoming
data = call_ok(client, 'list_sessions', 'ST001', 'teen', {'student_id': 'ST001', 'status': 'upcoming'})
print('Upcoming sessions:', [s['session_id'] for s in data['sessions']])

# Escalate to coach
result = call_ok(client, 'escalate_to_coach', 'P009', 'parent', {'student_id': 'ST009', 'reason': 'mentor_change', 'summary': 'test'})
print('Task ID:', result['task']['task_id'])

# Log feedback
result = call_ok(client, 'log_feedback', 'ST010', 'teen', {'student_id': 'ST010', 'text': 'test'})
print('Feedback ID:', result['feedback']['feedback_id'])
"
```

### Verify 86 tests pass

```powershell
python -m pytest tests -q
# 86 passed in ~5s
```