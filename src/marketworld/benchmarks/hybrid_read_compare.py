"""Paired measurement of separate and merged V9 evidence scans."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.storage.event_blocks import Row, _scalar
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.sealed_range import RangeBlock


class CountingReader(EvidenceReader):
    def __init__(self, db: sqlite3.Connection, run_id: str) -> None:
        super().__init__(db, run_id)
        self.decodes = 0

    def _decode(self, block: RangeBlock) -> tuple[list[Row], list[Row]]:
        if block != self._cached_block or self._cached_rows is None:
            self.decodes += 1
        return super()._decode(block)


def _scan(db: sqlite3.Connection, run_id: str, mode: str) -> dict[str, Any]:
    reader = CountingReader(db, run_id)
    timeline_digest = sha256()
    trades_digest = sha256()
    events = fills = 0
    started = time.perf_counter()
    if mode == "separate":
        for row in reader.timeline():
            timeline_digest.update(b"".join(map(_scalar, row)))
            events += 1
        for row in reader.trades():
            trades_digest.update(b"".join(map(_scalar, row)))
            fills += 1
    elif mode == "merged":
        for row, trades in reader.events():
            timeline_digest.update(b"".join(map(_scalar, row)))
            events += 1
            for trade in trades:
                trades_digest.update(b"".join(map(_scalar, trade)))
                fills += 1
    else:
        raise ValueError("unsupported scan mode")
    return {
        "seconds": time.perf_counter() - started,
        "decodes": reader.decodes,
        "timeline_rows": events,
        "trade_rows": fills,
        "timeline_sha256": timeline_digest.hexdigest(),
        "trades_sha256": trades_digest.hexdigest(),
    }


def compare_reads(source: Path, run_id: str, repeats: int = 5) -> dict[str, Any]:
    if type(repeats) is not int or not 1 <= repeats <= 20:
        raise ValueError("repeats must be 1..20")
    source = source.resolve(strict=True)
    samples: dict[str, list[dict[str, Any]]] = {"separate": [], "merged": []}
    expected: tuple[Any, ...] | None = None
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        for index in range(repeats):
            modes = ("separate", "merged") if index % 2 == 0 else ("merged", "separate")
            for mode in modes:
                sample = _scan(db, run_id, mode)
                evidence = tuple(sample[key] for key in (
                    "timeline_rows", "trade_rows", "timeline_sha256", "trades_sha256",
                ))
                if expected is None:
                    expected = evidence
                elif evidence != expected:
                    raise RuntimeError("scan modes produced different typed evidence")
                samples[mode].append(sample)
    summary = {
        mode: {
            "median_seconds": statistics.median(item["seconds"] for item in runs),
            "median_decodes": statistics.median(item["decodes"] for item in runs),
        }
        for mode, runs in samples.items()
    }
    return {
        "report_version": 1,
        "github_sha": os.environ.get("GITHUB_SHA"),
        "run_id": run_id,
        "database_bytes": source.stat().st_size,
        "repeats": repeats,
        "exact_typed_stream_digests_match": True,
        "samples": samples,
        "summary": summary,
        "notes": [
            "Read-only isolated V9 candidate, same snapshot, fresh reader each scan.",
            "Alternating paired runs on the same process; OS cache may be warm.",
            "Timing includes raw row traversal and identical typed digest construction.",
            "Counts actual decode calls inferred from identical cache-hit predicate.",
            "Not direct V9 market replay or a gateway throughput measurement.",
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--json-output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = compare_reads(args.database, args.run_id, args.repeats)
    with args.json_output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
