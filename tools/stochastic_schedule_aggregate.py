"""Validate all four native Windows research cells; no scoring or selection."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = {}
    for path in args.input.rglob("result.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        i = r["input"]
        key = (i["scene"], i["model"])
        assert key not in results
        assert i["source"] == args.source and i["platform"] == "Windows"
        assert r["status"] == "research-completed"
        assert all(
            r[field] is True
            for field in (
                "recovery_verified",
                "offline_read_only_replay_verified",
                "no_official_report",
                "matrix_admission_rejected",
                "public_prefix_verified",
            )
        )
        assert r["observations"]["seen"] == 180 and r["observations"]["hidden_keys"] == 0
        assert i["firms"] == 20 and i["background_traders"] == 100
        assert i["history_days"] == 120 and i["formal_windows"] == 180
        results[key] = r
    scenes = ("information_noise", "supply_crisis")
    models = ("economic-world-v1", "economic-network-accounting-v2")
    assert set(results) == {(s, m) for s in scenes for m in models}
    for scene in scenes:
        a, b = (results[scene, m] for m in models)
        assert a["input"]["seed"] == b["input"]["seed"]
        assert (
            a["input"]["schedule_commitment"]["private_events_sha256"]
            == b["input"]["schedule_commitment"]["private_events_sha256"]
        )
        assert a["observations"]["news"] == b["observations"]["news"]
    result = {
        "source": args.source,
        "status": "all-research-cells-verified",
        "cells": 4,
        "observations": 720,
        "durable_actions": sum(r["durable_actions"] for r in results.values()),
        "results": list(results.values()),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
