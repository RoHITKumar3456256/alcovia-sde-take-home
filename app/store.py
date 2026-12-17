"""In-memory store loaded from data/*.json (read-only originals).

Normalization applied once at load (documented in README):
- student IDs upper-cased (progress L010 uses "st003");
- progress dates parsed day-first when DD/MM/YYYY, output as ISO;
- duplicate identical session rows collapsed (S057 appears twice);
- session `internal_note` dropped entirely; `summary` = summary_for_family
  with ""/null normalized to None;
- all datetimes parsed timezone-aware; `now` comes only from meta.json.
"""

import json
import threading
from datetime import date, datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LOG_PATH = Path(__file__).resolve().parent.parent / "actions_log.jsonl"


from datetime import timedelta

_IST = timezone(timedelta(hours=5, minutes=30))  # Asia/Kolkata per meta.json


def parse_datetime(value: str) -> datetime:
    """Parse an ISO datetime. Accepts trailing Z. Naive values are assumed
    Asia/Kolkata (+05:30). Raises ValueError on malformed input."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_IST)
    return dt


def _parse_progress_date(value: str) -> date:
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        return datetime.strptime(text, "%d/%m/%Y").date()


def _norm_summary(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


class Store:
    def __init__(self, data_dir: Path = DATA_DIR, log_path: Path = LOG_PATH):
        self.data_dir = data_dir
        self.log_path = log_path
        self.lock = threading.RLock()
        self.load()

    # -- loading ---------------------------------------------------------
    def _read(self, name: str):
        return json.loads((self.data_dir / name).read_text(encoding="utf-8"))

    def load(self) -> None:
        with self.lock:
            meta = self._read("meta.json")
            self.now = parse_datetime(meta["now"])
            self.timezone_name = meta.get("timezone", "Asia/Kolkata")

            self.students = {}
            for s in self._read("students.json"):
                sid = s["student_id"].upper()
                self.students[sid] = {
                    "student_id": sid,
                    "name": str(s["name"]).strip(),
                    "grade": s["grade"],
                    "coach_id": s["coach_id"].upper(),
                    "parent_ids": [p.upper() for p in s.get("parent_ids", [])],
                    "status": s["status"],
                }

            self.parents = {}
            for p in self._read("parents.json"):
                pid = p["parent_id"].upper()
                self.parents[pid] = {
                    "parent_id": pid,
                    "student_ids": [x.upper() for x in p.get("student_ids", [])],
                }

            self.coaches = {}
            for c in self._read("coaches.json"):
                cid = c["coach_id"].upper()
                self.coaches[cid] = {
                    "coach_id": cid,
                    "student_ids": [x.upper() for x in c.get("student_ids", [])],
                }

            self.roadmaps = {}
            for r in self._read("roadmaps.json"):
                self.roadmaps[r["student_id"].upper()] = r

            self.sessions = []
            seen = set()
            for s in self._read("sessions.json"):
                key = json.dumps(s, sort_keys=True, ensure_ascii=False)
                if key in seen:  # identical duplicate row (S057)
                    continue
                seen.add(key)
                self.sessions.append(
                    {
                        "session_id": s["session_id"].upper(),
                        "student_id": s["student_id"].upper(),
                        "type": s["type"],
                        "mentor_name": s["mentor_name"],
                        "start": s["start"],  # raw string, echoed verbatim
                        "start_dt": parse_datetime(s["start"]),
                        "duration_min": s["duration_min"],
                        "status": s["status"],
                        "summary": _norm_summary(s.get("summary_for_family")),
                        # internal_note deliberately not retained
                    }
                )
            self.sessions_by_id = {s["session_id"]: s for s in self.sessions}

            self.progress = []
            for p in self._read("progress_logs.json"):
                d = _parse_progress_date(p["date"])
                self.progress.append(
                    {
                        "log_id": p["log_id"],
                        "student_id": str(p["student_id"]).upper(),
                        "date": d.isoformat(),
                        "date_obj": d,
                        "text": p["text"],
                    }
                )

            self.faqs = self._read("faqs.json")
            self._task_counter = 0
            self._feedback_counter = 0

    def reset(self) -> None:
        self.load()
        with self.lock:
            self.log_path.write_text("", encoding="utf-8")

    # -- lookups ---------------------------------------------------------
    def get_student(self, student_id: str):
        return self.students.get(student_id.upper())

    def get_session(self, session_id: str):
        return self.sessions_by_id.get(session_id.upper())

    def sessions_for_student(self, student_id: str):
        sid = student_id.upper()
        return [s for s in self.sessions if s["student_id"] == sid]

    def progress_for_student(self, student_id: str):
        sid = student_id.upper()
        rows = [p for p in self.progress if p["student_id"] == sid]
        return sorted(rows, key=lambda p: (p["date_obj"], p["log_id"]))

    # -- actions ---------------------------------------------------------
    def next_task_id(self) -> str:
        self._task_counter += 1
        return f"T-{self._task_counter:04d}"

    def next_feedback_id(self) -> str:
        self._feedback_counter += 1
        return f"FB-{self._feedback_counter:04d}"

    def append_action(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False)
        with self.lock:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def reschedule(self, session: dict, new_raw: str, new_dt: datetime) -> None:
        with self.lock:
            session["start"] = new_raw
            session["start_dt"] = new_dt
