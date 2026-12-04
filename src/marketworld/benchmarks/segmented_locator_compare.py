"""Compare full rebuild and binary-carry compaction on identical sorted batches."""

from __future__ import annotations

import argparse
import io
import json
import platform
import random
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.storage.locator_snapshot import load_snapshot, publish_snapshot
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.segmented_locator import SegmentedLocator


def _membership_screen(rows: int, repeats: int = 5) -> dict[str, Any]:
    """Compare generic segment scans with sequence-directed exact membership."""
    # Keep a non-power-of-two append count so the measured snapshot has several
    # binary-carry segments instead of collapsing into one perfect-tree segment.
    membership_batch = max(1, (rows + 112) // 113)
    rng = random.Random(104729)
    keys = [
        (rng.getrandbits(32).to_bytes(4, "big"), sequence)
        for sequence in range(1, rows + 1)
    ]
    snapshot = SegmentedLocator(fingerprint_bytes=4)
    for offset in range(0, rows, membership_batch):
        chunk = sorted(keys[offset:offset + membership_batch])
        snapshot, _ = snapshot.append(
            min(offset + membership_batch, rows), chunk, count=len(chunk),
        )

    timings: dict[str, list[float]] = {"scan_all_segments": [], "sequence_directed": []}
    for repeat in range(repeats):
        order = (
            ("scan_all_segments", "sequence_directed") if repeat % 2 == 0
            else ("sequence_directed", "scan_all_segments")
        )
        for mode in order:
            started = time.perf_counter()
            if mode == "scan_all_segments":
                exact = all(
                    sequence in snapshot.candidates(fp, limit=4096)
                    for fp, sequence in keys
                )
            else:
                exact = all(snapshot.contains(fp, sequence) for fp, sequence in keys)
            elapsed = time.perf_counter() - started
            if not exact:
                raise RuntimeError("segmented locator membership result differs")
            timings[mode].append(elapsed)
    medians = {
        name: sorted(samples)[len(samples) // 2] for name, samples in timings.items()
    }
    return {
        "rows": rows,
        "batch_rows": membership_batch,
        "segments": len(snapshot.segments),
        "fingerprint_bits": snapshot.fingerprint_bytes * 8,
        "repeats": repeats,
        "exact_membership": True,
        "median_seconds": medians,
        "sequence_directed_speedup": (
            medians["scan_all_segments"] / medians["sequence_directed"]
        ),
        "notes": [
            "Deterministic 32-bit synthetic fingerprints; collisions remain exact-checked.",
            "Measures immutable in-memory membership only, not SQLite I/O or sealing.",
            "The sequence-directed API checks the single segment owning the known sequence.",
        ],
    }


def compare(root: Path, *, rounds: int = 64, batch: int = 2000) -> dict[str, Any]:
    if not 1 <= rounds <= 128 or not 1 <= batch or rounds * batch > 1_000_000:
        raise ValueError("invalid synthetic workload")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    rng = random.Random(42)
    batches = [
        sorted(
            (rng.getrandbits(64).to_bytes(8, "big"), i)
            for i in range(j * batch + 1, (j + 1) * batch + 1)
        )
        for j in range(rounds)
    ]
    samples: dict[str, dict[str, Any]] = {}
    for arm in ("rebuild", "segments"):
        snapshot = SegmentedLocator()
        packed: PackedLocator | None = None
        all_rows: list[tuple[bytes, int]] = []
        total_bytes = 0
        steps = []
        started = time.perf_counter()
        for j, rows in enumerate(batches):
            all_rows.extend(rows)
            through = (j + 1) * batch
            tick = time.perf_counter()
            if arm == "rebuild":
                target = io.BytesIO()
                written = write_locator(
                    target, sorted(all_rows), count=len(all_rows), maximum=through,
                )
                packed = PackedLocator.open(target.getvalue())
                retained, segments = len(packed.data), 1
            else:
                snapshot, written = snapshot.append(through, rows, count=len(rows))
                retained, segments = snapshot.bytes, len(snapshot.segments)
            elapsed = time.perf_counter() - tick
            total_bytes += written
            steps.append({
                "round": j + 1, "encoded_bytes": written, "retained_bytes": retained,
                "segments": segments, "build_and_admission_seconds": elapsed,
            })
        wall = time.perf_counter() - started
        expected = sorted(all_rows)
        if arm == "rebuild":
            assert packed is not None
            actual = list(packed.rows())
        else:
            actual = list(snapshot.rows())
        if expected != actual:
            raise RuntimeError("final locator rows changed")
        samples[arm] = {
            "encoded_bytes": total_bytes, "wall_seconds": wall, "steps": steps,
            "retained_bytes": steps[-1]["retained_bytes"],
        }
    # Independently time publication; do not mix it with the algorithm-only pair.
    key = b"k" * 32
    with TemporaryDirectory(dir=root) as scratch:
        path = Path(scratch) / "derived.db"
        snapshot = SegmentedLocator()
        tag = None
        publication_seconds = 0.0
        peak = 0
        for j, rows in enumerate(batches):
            snapshot, _ = snapshot.append((j + 1) * batch, rows, count=len(rows))
            anchor = str(j).encode("ascii")
            started = time.perf_counter()
            tag = publish_snapshot(
                path, snapshot, run_id="synthetic", anchor=anchor, key=key, expected=tag,
            )
            publication_seconds += time.perf_counter() - started
            peak = max(peak, path.stat().st_size)
        assert tag is not None
        started = time.perf_counter()
        loaded = load_snapshot(path, run_id="synthetic", anchor=anchor, key=key, expected=tag)
        load_seconds = time.perf_counter() - started
        if loaded != snapshot or list(loaded.rows()) != sorted(row for b in batches for row in b):
            raise RuntimeError("published locator differs")
        sidecar = {
            "publication_seconds": publication_seconds,
            "final_load_seconds": load_seconds,
            "final_database_bytes": path.stat().st_size,
            "post_commit_database_bytes_peak": peak,
        }
    result = {
        "rows": rounds * batch, "rounds": rounds, "batch": batch,
        "samples": samples, "sidecar": sidecar,
        "membership_screen": _membership_screen(rounds * batch),
        "exact_final_rows": True,
        "encoded_write_reduction": 1 - samples["segments"]["encoded_bytes"]
        / samples["rebuild"]["encoded_bytes"],
        "algorithm_speedup": samples["rebuild"]["wall_seconds"]
        / samples["segments"]["wall_seconds"],
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "platform": platform.system(),
        "notes": [
            "One deterministic synthetic sample per arm; generation excluded.",
            "Logical encoder output, NOT physical disk write amplification.",
            "Publication reads retained segments and separately authenticates the snapshot.",
            "Database length sampled after commits; rollback journal peaks not measured.",
            "All files in the isolated temporary directory are disposable derived data.",
        ],
    }
    (root / "segmented-locator.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=64)
    parser.add_argument("--batch", type=int, default=2000)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, rounds=args.rounds, batch=args.batch), indent=2))


if __name__ == "__main__":
    main()
