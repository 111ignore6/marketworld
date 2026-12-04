"""Bounded read-only comparison of legacy and Zstandard checkpoint codecs."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from marketworld.runs.checkpoint import (
    CHECKPOINT_COMPRESSION,
    MAX_CHECKPOINT_BYTES,
    ZSTD_CHECKPOINT_COMPRESSION,
    decode_checkpoint,
    encode_checkpoint,
)

_MAX_TOTAL_RAW_BYTES = 256 * 1024 * 1024
_CODECS = (CHECKPOINT_COMPRESSION, ZSTD_CHECKPOINT_COMPRESSION)
_VARIANTS = {
    CHECKPOINT_COMPRESSION: (CHECKPOINT_COMPRESSION, None),
    "zstd-json-v1-level3": (ZSTD_CHECKPOINT_COMPRESSION, 3),
    "zstd-json-v1-level9": (ZSTD_CHECKPOINT_COMPRESSION, 9),
    "zstd-json-v1-level19": (ZSTD_CHECKPOINT_COMPRESSION, 19),
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _read_checkpoints(path: Path, raw_budget: int) -> list[tuple[int, str, bytes]]:
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        rows = connection.execute(
            "SELECT sequence, compression, state_blob FROM checkpoints "
            "ORDER BY sequence"
        ).fetchall()
    finally:
        connection.close()
    if not rows:
        raise ValueError("database contains no checkpoints")
    if len(rows) > 128:
        raise ValueError("checkpoint count exceeds the 128-row screen bound")
    total = 0
    output: list[tuple[int, str, bytes]] = []
    for sequence, compression, blob in rows:
        if (
            type(sequence) is not int or type(compression) is not str
            or compression not in _CODECS or type(blob) is not bytes
            or len(blob) > MAX_CHECKPOINT_BYTES
        ):
            raise ValueError("database contains an invalid or unsupported checkpoint")
        total += len(blob)
        if total > raw_budget:
            raise ValueError("checkpoint input exceeds the aggregate screen budget")
        output.append((sequence, compression, blob))
    return output


def _measure(
    checkpoints: list[tuple[int, str, bytes]], *, repeats: int,
) -> dict[str, Any]:
    states: list[tuple[int, dict[str, object], dict[str, list[float]]]] = []
    total_raw = 0
    encoder = json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    for sequence, compression, blob in checkpoints:
        state = decode_checkpoint(blob, compression)
        total_raw += sum(len(chunk.encode("utf-8")) for chunk in encoder.iterencode(state))
        states.append((sequence, state, {variant: [] for variant in _VARIANTS}))

    sizes: dict[str, int] = {variant: 0 for variant in _VARIANTS}
    exact: dict[str, bool] = {variant: True for variant in _VARIANTS}
    total_encode: dict[str, list[float]] = {variant: [] for variant in _VARIANTS}
    total_decode: dict[str, list[float]] = {variant: [] for variant in _VARIANTS}
    per_checkpoint: list[dict[str, Any]] = []

    for sequence, state, timings in states:
        encoded: dict[str, bytes] = {}
        for repeat in range(repeats):
            order = tuple(_VARIANTS) if repeat % 2 == 0 else tuple(reversed(_VARIANTS))
            for variant in order:
                codec, level = _VARIANTS[variant]
                start = time.perf_counter()
                blob = encode_checkpoint(
                    state, codec, zstd_level=19 if level is None else level,
                )
                timings[variant].append(time.perf_counter() - start)
                encoded[variant] = blob
        for variant, blob in encoded.items():
            codec, _level = _VARIANTS[variant]
            decoded: list[float] = []
            for _ in range(repeats):
                start = time.perf_counter()
                recovered = decode_checkpoint(blob, codec)
                decoded.append(time.perf_counter() - start)
                exact[variant] = exact[variant] and recovered == state
            total_encode[variant].append(statistics.median(timings[variant]))
            total_decode[variant].append(statistics.median(decoded))
            sizes[variant] += len(blob)
            per_checkpoint.append({
                "sequence": sequence,
                "codec": variant,
                "encoded_bytes": len(blob),
                "median_encode_seconds": round(statistics.median(timings[variant]), 8),
                "median_decode_seconds": round(statistics.median(decoded), 8),
                "exact_state_round_trip": exact[variant],
            })

    legacy_bytes = sizes[CHECKPOINT_COMPRESSION]
    methods = {
        variant: {
            "checkpoint_blob_bytes": sizes[variant],
            "saving_vs_legacy_fraction": (
                1 - sizes[variant] / legacy_bytes if legacy_bytes else 0.0
            ),
            "median_encode_seconds_per_checkpoint": round(
                statistics.median(total_encode[variant]), 8,
            ),
            "median_decode_seconds_per_checkpoint": round(
                statistics.median(total_decode[variant]), 8,
            ),
            "exact_state_round_trip": exact[variant],
        }
        for variant in _VARIANTS
    }
    return {
        "checkpoint_count": len(checkpoints),
        "canonical_json_bytes": total_raw,
        "repeats": repeats,
        "methods": methods,
        "per_checkpoint": per_checkpoint,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument(
        "--raw-budget", type=int, default=_MAX_TOTAL_RAW_BYTES,
        help="maximum aggregate checkpoint bytes read from SQLite",
    )
    args = parser.parse_args()
    if not args.database.is_file():
        raise SystemExit("checkpoint screen database does not exist")
    if not 1 <= args.repeats <= 15 or not 1 <= args.raw_budget <= _MAX_TOTAL_RAW_BYTES:
        raise SystemExit("invalid repeat count or aggregate checkpoint budget")

    source_hash = _sha256_file(args.database)
    checkpoints = _read_checkpoints(args.database, args.raw_budget)
    measured = _measure(checkpoints, repeats=args.repeats)
    if _sha256_file(args.database) != source_hash:
        raise SystemExit("read-only source database changed during the screen")
    if not all(item["exact_state_round_trip"] for item in measured["methods"].values()):
        raise SystemExit("a checkpoint codec did not recover the exact state")
    report = {
        "schema": "marketworld-checkpoint-codec-screen-v1",
        "source_sha256": source_hash,
        "source_database_bytes": args.database.stat().st_size,
        "software": {
            "python": ".".join(map(str, sys.version_info[:3])),
            "zstandard": importlib.metadata.version("zstandard"),
        },
        **measured,
        "source_unchanged": True,
        "scope": (
            "Read-only bounded checkpoint codec screen with exact decoded state; "
            "not a persisted SQLite rebuild or end-to-end recovery measurement."
        ),
    }
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
