"""Re-record console/tests/fixtures/engine-events.sample.json from the real engine.

Runs the engine API in-process (FastAPI TestClient, offline heuristic provider), reviews the console's
sample diff (console/lib/sample.ts) and saves the SSE event stream with timestamps/durations zeroed.

    python console/scripts/record_engine_events.py        # from the repo root, engine installed
"""
import json
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from review_pilot.api.app import create_app
from review_pilot.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "console" / "lib" / "sample.ts"
OUT = ROOT / "console" / "tests" / "fixtures" / "engine-events.sample.json"


def main() -> int:
    diff = re.search(r"SAMPLE_DIFF = `(.*?)`;", SAMPLE.read_text(encoding="utf-8"), re.S).group(1)
    settings = lambda: Settings.from_env().model_copy(update={"llm_provider": "heuristic"})  # noqa: E731
    client = TestClient(create_app(settings_factory=settings, run_inline=True))
    r = client.post("/api/reviews/diff", json={"diff": diff, "title": "Sample: orders endpoint"})
    r.raise_for_status()
    events = []
    with client.stream("GET", f"/api/reviews/{r.json()['job_id']}/events") as s:
        for line in s.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    for e in events:  # wall-clock values make the fixture unstable
        e["ts"] = 0
        if "ms" in e:
            e["ms"] = 0
    OUT.write_text(json.dumps(events, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(events)} events to {OUT.relative_to(ROOT)}")
    return 0 if events and events[-1].get("status") == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
