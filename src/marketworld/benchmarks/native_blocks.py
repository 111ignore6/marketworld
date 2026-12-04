"""Paired Python/Rust kernel benchmark on the same actual evidence."""

from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import sqlite3
import time
from collections.abc import Sequence
from contextlib import closing
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any, cast

from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.event_blocks import read_events, source_rows, write_events


def profile(source: Path, repeats: int = 5) -> dict[str, Any]:
    if not 1 <= repeats <= 9:
        raise ValueError("repeats must be 1..9")
    modes = ("python", "rust-bit", "rust")
    samples: dict[str, list[dict[str, Any]]] = {mode: [] for mode in modes}
    hotspots: dict[str, Any] = {}
    reference: tuple[str, int, int] | None = None
    with (
        TemporaryDirectory(prefix="mw-native-") as directory,
        closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db,
    ):
        db.execute("BEGIN")
        path = Path(directory) / "evidence.bin"
        for i in range(repeats):
            for backend in modes[i % len(modes):] + modes[:i % len(modes)]:
                with use_kernel(backend):
                    started = time.perf_counter()
                    with path.open("wb") as stream:
                        counts = write_events(db, stream, "column", "zstd")
                    write_seconds = time.perf_counter() - started
                    started = time.perf_counter()
                    with path.open("rb") as stream:
                        rows = sum(1 for _ in read_events(stream))
                    read_seconds = time.perf_counter() - started
                    with path.open("rb") as stream:
                        fingerprint = sha256()
                        while chunk := stream.read(1024 * 1024):
                            fingerprint.update(chunk)
                    actual = (fingerprint.hexdigest(), path.stat().st_size, rows)
                    if reference is None:
                        reference = actual
                    if actual != reference or rows != sum(counts.values()):
                        raise RuntimeError("native kernel changed exact evidence stream")
                    # Validate decoded rows outside timed sections, not just count/hash.
                    with path.open("rb") as stream:
                        original = ((tag, row) for tag in (1, 2) for row in source_rows(db, tag))
                        for left, right in zip_longest(read_events(stream), original):
                            if left is None or right is None or left != right:
                                raise RuntimeError("native decoder changed original rows")
                            if tuple(map(type, left[1])) != tuple(map(type, right[1])):
                                raise RuntimeError("native decoder changed original types")
                    samples[backend].append({
                        "write_seconds": write_seconds, "read_seconds": read_seconds,
                        "bytes": actual[1], "rows": rows,
                    })
        # Profiling is a separate run and never included in the paired timings.
        for backend in modes:
            with use_kernel(backend):
                profiler = cProfile.Profile()
                profiler.enable()
                with path.open("wb") as stream:
                    write_events(db, stream, "column", "zstd")
                with path.open("rb") as stream:
                    sum(1 for _ in read_events(stream))
                profiler.disable()
                stats = pstats.Stats(profiler)
                entries = sorted(
                    cast(Any, stats).stats.items(), key=lambda item: item[1][2], reverse=True
                )
                hotspots[backend] = [
                    {"file": Path(key[0]).name, "line": key[1], "function": key[2],
                     "self_seconds": value[2], "cumulative_seconds": value[3]}
                    for key, value in entries[:15]
                ]
    archive_samples = _archive_profile(source, modes)
    return {
        "full_archive_single_sample": archive_samples,
        "scope": "projection encode/decode including SQLite scan and Zstd, not gateway/restore",
        "repeats": repeats,
        "byte_identical": True,
        "exact_decoded_rows_and_types": True,
        "summary": {
            name: {
                "median_write_seconds": median([r["write_seconds"] for r in rows]),
                "median_read_seconds": median([r["read_seconds"] for r in rows]),
                "bytes": rows[0]["bytes"], "rows": rows[0]["rows"],
            }
            for name, rows in samples.items()
        },
        "samples": samples,
        "hotspots": hotspots,
    }



def _archive_profile(source: Path, modes: Sequence[str]) -> dict[str, Any]:
    """One complete archive/restore sample per mode, separate from projection medians."""
    results: dict[str, Any] = {}
    with TemporaryDirectory(prefix="mw-native-full-") as directory:
        root = Path(directory)
        expected = None
        for mode in modes:
            archive = root / "full.mwn"
            restored = root / "restored.sqlite3"
            with use_kernel(mode):
                a = archive_next(source, archive)
                r = restore_next(archive, restored)
            if expected is None:
                expected = a["tables"]
            if a["tables"] != expected or r["tables"] != expected or not r["verified"]:
                raise RuntimeError("native archive changed logical evidence")
            results[mode] = {
                "archive_bytes": a["archive_bytes"],
                "archive_seconds": a["elapsed_seconds"],
                "restore_seconds": r["elapsed_seconds"],
                "restore_stage_seconds": r["restore_stage_seconds"],
                "recovery_detail_seconds": r["recovery_detail_seconds"],
                "verified": True,
            }
            archive.unlink()
            restored.unlink()
    return results


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)
    report = profile(args.database, args.repeats)
    args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
