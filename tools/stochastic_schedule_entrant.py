"""Research-only external JSONL probe; reads only public requests."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "entrants"))
from economic_baseline import Baseline  # type: ignore[import-not-found]  # noqa: E402


def keys(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from keys(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from keys(value)


baseline = Baseline("fundamental", 987654321)
seen = 0
news = []
actions = 0
projection = hashlib.sha256()
for line in sys.stdin:
    request = json.loads(line)
    assert set(keys(request)).isdisjoint(
        {
            "seed",
            "world_seed",
            "scenario",
            "private_events",
            "private_truth",
            "research_schedule_version",
            "schedule_commitment",
            "truth",
            "duration_days",
            "capacity_bps",
            "demand_bps",
        }
    )
    world = request["world"]
    assert world["day"] >= 0
    assert all(
        d["effective_day"] <= world["day"] - 2 and d["published_day"] == world["day"]
        for d in world["disclosures"]
    )
    assert all(day["day"] < 0 for day in request.get("public_reference_history", []))
    projection.update(
        json.dumps(world, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    )
    for event in world["news"]:
        news.append(
            {
                "day": world["day"],
                "window": world["window"],
                "event": event["event_id"],
                "correction": event["corrects_event_id"],
            }
        )
    reply = baseline.decide(request)
    actions += len(reply["actions"])
    seen += 1
    Path("entrant-observations.json").write_text(
        json.dumps(
            {
                "seen": seen,
                "news": news,
                "actions": actions,
                "hidden_keys": 0,
                "world_projection_sha256": projection.hexdigest(),
            }
        ),
        encoding="utf-8",
    )
    print(json.dumps(reply, separators=(",", ":")), flush=True)
