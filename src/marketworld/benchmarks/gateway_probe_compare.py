"""Paired durable gateway comparison, retaining the full SQLite evidence contract."""

from __future__ import annotations

import argparse
import json
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage.sqlite import SQLiteStore


def compare(root: Path, pairs: int = 10000, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 10:
        raise ValueError("invalid comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    original = SQLiteStore.record_action
    results: dict[str, list[dict[str, Any]]] = {"double_probe": [], "fenced_append": []}
    expected = None

    def baseline(store: SQLiteStore, *args: Any, **kwargs: Any) -> int:
        kwargs["known_absent"] = False
        return original(store, *args, **kwargs)

    for index in range(repeats):
        order = ("double_probe", "fenced_append")
        if index % 2:
            order = ("fenced_append", "double_probe")
        for name in order:
            path = root / f"{index}-{name}.sqlite3"
            report: dict[str, Any] = {}
            with patch.object(
                SQLiteStore, "record_action", baseline if name == "double_probe" else original,
            ):
                _generate(path, pairs, "short", report)
            actual = _recover_v8(path)[RUN_ID]["state_fingerprint"]
            if actual != report["live_state_fingerprint"]:
                raise RuntimeError("recovery state differs from live state")
            if expected is None:
                expected = actual
            elif actual != expected:
                raise RuntimeError("paired gateway changed state")
            report["database_bytes"] = path.stat().st_size
            results[name].append(report)
    medians = {
        name: statistics.median(row["durable_action_seconds"] for row in rows)
        for name, rows in results.items()
    }
    return {
        "actions_per_sample": pairs * 2, "repeats": repeats,
        "median_action_seconds": medians,
        "median_actions_per_second": {
            name: pairs * 2 / elapsed for name, elapsed in medians.items()
        },
        "speedup": medians["double_probe"] / medians["fenced_append"],
        "exact_recovered_state_match": True, "samples": results,
        "scope": "same source policy and durability; isolates redundant identity SELECT",
        "notes": "Both paths use the same compact receipt serialization and unique index.",
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=10000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
