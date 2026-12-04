"""Paired full RunManager recovery on one source with pinned old/new Python trees."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from statistics import median
from typing import Any

WORKER = """
import cProfile, json, pstats, sys, time
from marketworld.storage.sqlite import SQLiteStore
from marketworld.participants.service import RunManager
from marketworld.benchmarks.checkpoints import _state_fingerprint
"""


# The baseline predates _RecoveryTimedStore. Use a common local subclass.
WORKER += """
class TimedStore(SQLiteStore):
    hash_seconds = 0.0
    def verify_hash_chain(self, run_id):
        start = time.perf_counter()
        try:
            return super().verify_hash_chain(run_id)
        finally:
            self.hash_seconds += time.perf_counter() - start
store = TimedStore(sys.argv[1])
try:
    profiler = cProfile.Profile() if len(sys.argv) > 2 else None
    if profiler is not None:
        profiler.enable()
    started = time.perf_counter()
    manager = RunManager(store)
    elapsed = time.perf_counter() - started
    if profiler is not None:
        profiler.disable()
    fingerprints = {
        row['run_id']: _state_fingerprint(manager.get_run(row['run_id']).export_state())
        for row in store.list_runs()
    }
    result = {'recovery_seconds': elapsed, 'hash_seconds': store.hash_seconds,
              'states': fingerprints}
    if profiler is not None:
        rows = pstats.Stats(profiler).stats.items()
        result['hotspots'] = [
            {'file': key[0], 'line': key[1], 'function': key[2], 'calls': value[1],
             'self_seconds': value[2], 'cumulative_seconds': value[3]}
            for key, value in sorted(rows, key=lambda item: item[1][2], reverse=True)[:30]
        ]
    print(json.dumps(result))
finally:
    store.close()
"""


def compare(source: Path, baseline: Path, candidate: Path, repeats: int) -> dict[str, Any]:
    if not 1 <= repeats <= 9:
        raise ValueError("repeats must be 1..9")
    source = source.resolve(strict=True)
    roots = {"baseline": baseline.resolve(strict=True), "candidate": candidate.resolve(strict=True)}
    samples: dict[str, list[dict[str, Any]]] = {name: [] for name in roots}
    expected = None
    for i in range(repeats):
        order = ("baseline", "candidate") if i % 2 == 0 else ("candidate", "baseline")
        for mode in order:
            env = {**os.environ, "PYTHONPATH": str(roots[mode] / "src")}
            raw = subprocess.check_output(
                [sys.executable, "-c", WORKER, str(source)], cwd=roots[mode],
                env=env, text=True,
            )
            result = json.loads(raw)
            if expected is None:
                expected = result["states"]
            if result["states"] != expected:
                raise RuntimeError("recovery changed exported market state")
            samples[mode].append(result)
    env = {**os.environ, "PYTHONPATH": str(roots["candidate"] / "src")}
    profile = json.loads(subprocess.check_output(
        [sys.executable, "-c", WORKER, str(source), "profile"],
        cwd=roots["candidate"], env=env, text=True,
    ))
    if profile["states"] != expected:
        raise RuntimeError("profiled recovery changed exported market state")
    return {
        "separate_profile_hotspots": profile["hotspots"],
        "scope": "fresh subprocess RunManager recovery; excludes opening DB and state fingerprint",
        "repeats": repeats,
        "exact_state_match": True,
        "summary": {
            mode: {
                key: median([row[key] for row in rows])
                for key in ("recovery_seconds", "hash_seconds")
            }
            for mode, rows in samples.items()
        },
        "samples": samples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--json-output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.database, args.baseline, args.candidate, args.repeats)
    args.json_output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
