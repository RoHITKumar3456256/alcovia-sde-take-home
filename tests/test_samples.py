"""All eight official sample calls must reproduce exactly."""

import json
from pathlib import Path

from tests.conftest import call

SAMPLES = json.loads(
    (Path(__file__).parent.parent / "data" / "sample_calls.json").read_text(
        encoding="utf-8"
    )
)


def test_all_official_samples(client):
    for entry in SAMPLES:
        # Action samples mutate state; replay each from a clean slate.
        client.post("/reset")
        req = entry["request"]
        body = call(client, entry["tool"], req["caller_id"], req["role"], req.get("args", {}))
        expected = entry["response"]
        assert body["ok"] is True, f"{entry['tool']}: {body}"
        if entry["tool"] == "search_faqs":
            # Spec: right entry first, others after it are fine.
            assert body["data"]["results"], body
            assert body["data"]["results"][0] == expected["data"]["results"][0]
        elif entry["tool"] == "escalate_to_coach":
            task = body["data"]["task"]
            assert task["student_id"] == expected["data"]["task"]["student_id"]
            assert task["coach_id"] == expected["data"]["task"]["coach_id"]
            assert task["reason"] == expected["data"]["task"]["reason"]
            assert task["task_id"]
        elif entry["tool"] == "log_feedback":
            fb = body["data"]["feedback"]
            assert fb["student_id"] == expected["data"]["feedback"]["student_id"]
            assert fb["feedback_id"]
        else:
            assert body["data"] == expected["data"], (
                f"{entry['tool']}\n got={body['data']}\n exp={expected['data']}"
            )
