"""Paired whole V10 build/recovery comparisons for Python encoding paths."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from marketworld.benchmarks.bit_chunk_compare import scalar_pack, scalar_unpack
from marketworld.benchmarks.column_selection_compare import legacy_integer_column
from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage import event_blocks
from marketworld.storage.event_blocks import Reader, Value
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid


def legacy_unpack(reader: Reader, count: int, width: int) -> list[int]:
    return scalar_unpack(reader.take((count * width + 7) // 8), count, width)


def compare(
    root: Path, pairs: int = 50000, repeats: int = 2, mode: str = "bit",
) -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 5:
        raise ValueError("invalid codec comparison size")
    if mode not in ("bit", "column"):
        raise ValueError("invalid comparison mode")
    candidate_column = event_blocks._column

    def legacy_column(values: Sequence[Value]) -> bytes:
        if all(type(value) is int for value in values):
            return legacy_integer_column(cast(Sequence[int], values))
        return candidate_column(values)

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    head = _generate(source, pairs, "short")
    expected = _recover_v8(source)
    samples: dict[str, list[dict[str, Any]]] = {"legacy": [], "dispatched": []}
    for repeat in range(repeats):
        for name in ("legacy", "dispatched") if repeat % 2 == 0 else (
            "dispatched", "legacy",
        ):
            path = root / f"{repeat}-{name}.sqlite3"
            with ExitStack() as stack:
                stack.enter_context(patch.object(event_blocks, "native_kernel", return_value=None))
                stack.enter_context(
                    patch.object(event_blocks, "native_column_kernel", return_value=None)
                )
                if name == "legacy" and mode == "bit":
                    stack.enter_context(patch.object(event_blocks, "_pack", scalar_pack))
                    stack.enter_context(patch.object(event_blocks, "_unpack", legacy_unpack))
                if name == "legacy" and mode == "column":
                    stack.enter_context(patch.object(event_blocks, "_column", legacy_column))
                started = time.perf_counter()
                build_hybrid_direct(
                    source, path, RUN_ID, through_sequence=max(1, head * 9 // 10),
                    codec="zstd", compact=True,
                )
                built = time.perf_counter()
                actual = recover_hybrid(path)["runs"]
                recovered = time.perf_counter()
            if actual != expected:
                raise RuntimeError("Python kernel changed recovered market state")
            samples[name].append({
                "build_seconds": built - started,
                "recovery_seconds": recovered - built,
                "database_bytes": path.stat().st_size,
            })
    medians = {
        name: {
            field: statistics.median(row[field] for row in rows)
            for field in ("build_seconds", "recovery_seconds", "database_bytes")
        }
        for name, rows in samples.items()
    }
    if len({row["database_bytes"] for rows in samples.values() for row in rows}) != 1:
        raise RuntimeError("byte-equivalent bit kernel changed database file size")
    result = {
        "actions": pairs * 2, "repeats": repeats, "mode": mode, "exact_state_match": True,
        "medians": medians, "samples": samples,
        "speedup": {
            field: medians["legacy"][field] / medians["dispatched"][field]
            for field in ("build_seconds", "recovery_seconds")
        },
        "notes": [
            "Same source, 90% sealed V10, 1024-row Zstd, alternating order.",
            "Native bit and column kernels explicitly disabled in both paths.",
            "Build includes exact raw evidence verification; recovery includes semantic replay.",
            "Legacy wrappers are only used on valid generated data; not a production decoder.",
            "File length and state agree; per-width tests separately assert exact packed bytes.",
            "Retained lab copies, no RSS or disk peak assertion.",
        ],
    }
    (root / "codec-fallback.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50000)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--mode", choices=("bit", "column"), default="bit")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats, args.mode),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
