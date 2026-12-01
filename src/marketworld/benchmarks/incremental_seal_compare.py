"""Compare extending a 50% sealed candidate to rebuilding a 90% sealed candidate."""

from __future__ import annotations

import argparse
import json
import shutil
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_incremental import extend_sealed_prefix
from marketworld.storage.hybrid_recovery import recover_hybrid


def compare(root: Path, pairs: int, codec: str, compact: bool) -> dict[str, Any]:
    if not 1 <= pairs <= 500_000:
        raise ValueError("invalid workload size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    existing = root / "extended.sqlite3"
    rebuilt = root / "rebuilt.sqlite3"
    delayed = root / "delayed.sqlite3"
    generation: dict[str, Any] = {}
    head = _generate(source, pairs, "short", generation)
    initial = head // 2
    final = head * 9 // 10
    before = build_hybrid_direct(
        source, existing, RUN_ID, through_sequence=initial, codec=codec, compact=compact,
    )
    shutil.copyfile(existing, delayed)
    start = time.perf_counter()
    delayed_result = extend_sealed_prefix(
        source, delayed, RUN_ID, through_sequence=final, codec=codec, reuse_pages=False,
    )
    delayed_seconds = time.perf_counter() - start
    start = time.perf_counter()
    extended = extend_sealed_prefix(
        source, existing, RUN_ID, through_sequence=final, codec=codec,
    )
    extend_seconds = time.perf_counter() - start
    start = time.perf_counter()
    direct = build_hybrid_direct(
        source, rebuilt, RUN_ID, through_sequence=final, codec=codec, compact=compact,
    )
    rebuild_seconds = time.perf_counter() - start
    first = recover_hybrid(existing)
    second = recover_hybrid(rebuilt)
    if (
        first != second or recover_hybrid(delayed) != first
        or first["runs"][RUN_ID]["state_fingerprint"] != generation["live_state_fingerprint"]
    ):
        raise RuntimeError("incremental sealing changed recovered state")
    result = {
        "actions": pairs * 2, "codec": codec, "compact": compact,
        "initial_prefix": initial, "final_prefix": final,
        "initial": before, "incremental": extended, "rebuild": direct,
        "delayed_reclaim": delayed_result, "delayed_reclaim_seconds": delayed_seconds,
        "extension_seconds": extend_seconds, "fresh_rebuild_seconds": rebuild_seconds,
        "exact_state_match": True,
        "notes": [
            "Single sample, same source and process, delayed then block reclaim then rebuild.",
            "The delayed and block-reclaim candidates start from identical file copies.",
            "Initial 50% candidate already exists; its original construction is excluded.",
            "Extension retains old blocks and reuses pages without VACUUM.",
            "File bytes are retained sizes, not temporary peak or allocated disk usage.",
            "Full raw verification remains mandatory, so extension is not O(delta) yet.",
            "Offline same-head candidate only; no live append or production migration.",
        ],
    }
    (root / "comparison.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50_000)
    parser.add_argument("--codec", choices=("zstd", "deflate", "lz4"), default="zstd")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.codec, args.compact),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
