"""Compare actual MarketWorld evidence with equal row/column scopes and codecs."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.storage.event_blocks import CODECS, LAYOUTS, read_events, source_rows, write_events


def _expected(connection: sqlite3.Connection) -> Iterator[tuple[int, Any]]:
    for tag in (1, 2):
        for row in source_rows(connection, tag):
            yield tag, row


def profile(source: Path, repeats: int = 3, block_rows: int = 4096) -> dict[str, Any]:
    if not 1 <= repeats <= 9:
        raise ValueError("repeats must be 1..9")
    source = source.resolve(strict=True)
    modes = [(layout, codec) for layout in LAYOUTS for codec in CODECS]
    samples: dict[str, list[dict[str, Any]]] = {
        f"{layout}-{codec}": [] for layout, codec in modes
    }
    with (
        TemporaryDirectory(prefix="mw-next-") as folder,
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as connection,
    ):
        connection.execute("BEGIN")
        scratch = Path(folder) / "blocks.bin"
        for repeat in range(repeats):
            shift = repeat % len(modes)
            for layout, codec in modes[shift:] + modes[:shift]:
                start = time.perf_counter()
                with scratch.open("xb") as stream:
                    counts = write_events(connection, stream, layout, codec, block_rows)
                write_seconds = time.perf_counter() - start
                start = time.perf_counter()
                with scratch.open("rb") as stream:
                    decoded_count = sum(1 for _ in read_events(stream))
                read_seconds = time.perf_counter() - start
                with scratch.open("rb") as stream:
                    for actual, expected in zip_longest(
                        read_events(stream), _expected(connection)
                    ):
                        if actual != expected or actual is None or expected is None:
                            raise RuntimeError("event block changed original evidence")
                        if tuple(map(type, actual[1])) != tuple(map(type, expected[1])):
                            raise RuntimeError("event block changed SQLite storage classes")
                if decoded_count != sum(counts.values()):
                    raise RuntimeError("event count mismatch")
                samples[f"{layout}-{codec}"].append({
                    "bytes": scratch.stat().st_size,
                    "counts": counts,
                    "write_seconds": write_seconds,
                    "read_seconds": read_seconds,
                    "exact_rows_match": True,
                })
                scratch.unlink()
    return {
        "scope": "timeline and action_trades only; not a full database or archive",
        "repeats": repeats,
        "block_rows": block_rows,
        "source_main_database_bytes": source.stat().st_size,
        "summary": {
            mode: {
                "bytes": median([sample["bytes"] for sample in runs]),
                "counts": runs[0]["counts"],
                "median_write_seconds": median([sample["write_seconds"] for sample in runs]),
                "median_read_seconds": median([sample["read_seconds"] for sample in runs]),
                "exact_rows_match": all(sample["exact_rows_match"] for sample in runs),
            }
            for mode, runs in samples.items()
        },
        "samples": samples,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--json-output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--block-rows", type=int, default=4096)
    args = parser.parse_args(argv)
    result = profile(args.database, args.repeats, args.block_rows)
    args.json_output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
