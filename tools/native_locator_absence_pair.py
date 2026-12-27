"""Actual sealed V14 same-input negative/positive locator proof and timings."""

from __future__ import annotations

import argparse
import json
import runpy
import sqlite3
import statistics
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.locator_kernel import use_locator_kernel


def main(output: Path) -> int:
    import marketworld_block_kernel as kernel

    if kernel.LOCATOR_API != 2:
        raise RuntimeError("required Rust packed locator ABI missing")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    data = {"status": "incomplete", "native_calls": 0}
    original = kernel.locator_candidates

    def counted(*args, **kwargs):
        data["native_calls"] += 1
        return original(*args, **kwargs)

    try:
        with TemporaryDirectory(prefix="mwl-") as directory:
            world = Path(directory) / "world"
            script = (
                Path(__file__).resolve().parents[1]
                / "examples/entrants/economic_execution_probe.py"
            )
            decide = runpy.run_path(str(script))["decide"]
            with use_locator_kernel("python"):
                report = run_economic_trial(
                    WorldConfig(42, "information_noise", firms=20, background_traders=100),
                    world,
                    lambda request: json.dumps(decide(request), allow_nan=False),
                    background_group_traders=64,
                    history_mode="continuous-v1",
                    maker_policy="inventory-v1",
                    liquidity_profile="notional-v1",
                    range_codec="zstd-9",
                    budget=TrialBudget(wall_seconds=300),
                )
            data["actual_source"] = {
                key: report[key]
                for key in (
                    "companies",
                    "background_traders",
                    "decision_windows",
                    "entrant_accepted",
                    "entrant_fills_on_actions",
                    "recovery_verified",
                    "database_bytes",
                    "wall_seconds",
                    "storage_profile",
                )
            }
            db_path = world / "market.sqlite3"
            before = sha256(db_path.read_bytes()).hexdigest()
            with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("BEGIN")
                with use_locator_kernel("python"):
                    reader = EvidenceReader(db, "economic-trial")
                    locator = reader._binary_locator()
                    assert locator is not None
                    positive = []
                    for seq in range(101, reader.prefix, max(1, reader.prefix // 160)):
                        row = reader.timeline_at(seq)
                        if row is not None and isinstance(row[4], str) and isinstance(row[5], str):
                            positive.append((row[4], row[5]))
                        if len(positive) >= 128:
                            break
                if len(positive) < 64:
                    raise ValueError("actual source has insufficient known action identities")
                negative = [
                    (positive[i % len(positive)][0], f"native-locator-fixture-absent-{i}")
                    for i in range(128 * 32)
                ]
                cases = {
                    "negative_only": [negative[i : i + 128] for i in range(0, len(negative), 128)],
                    "mixed": [positive[:64] + negative[:64]],
                }
                data["sealed_prefix"] = reader.prefix
                data["head"] = reader.head
                data["measurements"] = {}
                arm_names = ["python_reference", "python_batch", "rust_batch"]
                with patch.object(kernel, "locator_candidates", counted):
                    for label, groups in cases.items():
                        records = []
                        for rep in range(5):
                            outputs = {}
                            timings = {}
                            for arm in arm_names[rep % 3 :] + arm_names[: rep % 3]:
                                backend = "rust" if arm == "rust_batch" else "python"
                                with use_locator_kernel(backend):
                                    wall, cpu = time.perf_counter(), time.process_time()
                                    outputs[arm] = [
                                        reader._absent_binary_batch(locator, keys)
                                        if arm == "python_batch"
                                        else reader.absent_action_keys(keys)
                                        for keys in groups
                                    ]
                                    timings[arm] = {
                                        "wall_seconds": time.perf_counter() - wall,
                                        "cpu_seconds": time.process_time() - cpu,
                                    }
                            if (
                                not outputs[arm_names[0]]
                                == outputs[arm_names[1]]
                                == outputs[arm_names[2]]
                            ):
                                raise ValueError("actual locator absence set differed")
                            expected = (
                                [set(keys) for keys in groups]
                                if label == "negative_only"
                                else [set(negative[:64])]
                            )
                            if outputs[arm_names[0]] != expected:
                                raise ValueError("actual known positive/negative identity differs")
                            records.append(timings)
                        data["measurements"][label] = {
                            "exact": True,
                            "actual_queries": sum(map(len, groups)),
                            "raw": records,
                            "median": {
                                a: {
                                    f: statistics.median(row[a][f] for row in records)
                                    for f in ("wall_seconds", "cpu_seconds")
                                }
                                for a in arm_names
                            },
                        }
                db.rollback()
            data["source_unchanged"] = sha256(db_path.read_bytes()).hexdigest() == before
            if data["source_unchanged"] and data["native_calls"] > 0:
                data["status"] = "verified_native_component"
    except Exception as exc:
        data["error_type"] = type(exc).__name__
        for name in ("errno", "winerror", "sqlite_errorcode", "sqlite_errorname"):
            value = getattr(exc, name, None)
            if type(value) in (int, str) and len(str(value)) < 100:
                data[name] = value
    (output / "summary.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps({"status": data["status"], "native_calls": data["native_calls"]}))
    return 0 if data["status"] == "verified_native_component" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(main(parser.parse_args().output))
