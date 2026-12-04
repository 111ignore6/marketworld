"""Compare immutable packed locators with the V10 SQLite fingerprint table."""

from __future__ import annotations

import argparse
import json
import platform
import random
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.storage.packed_locator import PackedLocator, write_locator

_RUN = "profile-persisted"


def _compare(db: sqlite3.Connection, path: Path, repeats: int) -> dict[str, Any]:
    db.execute("BEGIN")
    count, maximum = db.execute(
        "SELECT COUNT(*),COALESCE(MAX(sequence),0) FROM sealed_action_fingerprints WHERE run_id=?",
        (_RUN,),
    ).fetchone()
    sql = (
        "SELECT fingerprint,sequence FROM sealed_action_fingerprints "
        "WHERE run_id=? ORDER BY fingerprint,sequence"
    )
    started = time.perf_counter()
    with path.open("xb") as target:
        size = write_locator(target, db.execute(sql, (_RUN,)), count=count, maximum=maximum)
    build_seconds = time.perf_counter() - started
    started = time.perf_counter()
    locator = PackedLocator.open(path.read_bytes())
    admission_seconds = time.perf_counter() - started
    rng = random.Random(84)
    wanted = set(rng.sample(range(count), min(count, 2000)))
    probes = []
    for index, (packed, stored) in enumerate(zip_longest(locator.rows(), db.execute(sql, (_RUN,)))):
        if packed != stored or packed is None:
            raise RuntimeError("packed rows differ from authoritative SQL rows")
        if index in wanted:
            probes.append(packed[0])
    probes.extend(rng.getrandbits(64).to_bytes(8, "big") for _ in range(1000))
    rng.shuffle(probes)

    def sql_query() -> list[tuple[int, ...]]:
        return [
            tuple(row[0] for row in db.execute(
                "SELECT sequence FROM sealed_action_fingerprints "
                "WHERE run_id=? AND fingerprint=? ORDER BY sequence", (_RUN, fp),
            ))
            for fp in probes
        ]

    def packed_query() -> list[tuple[int, ...]]:
        return [locator.candidates(fp, limit=4096) for fp in probes]

    expected = sql_query()
    if packed_query() != expected:
        raise RuntimeError("packed lookup candidates differ")
    samples: dict[str, list[float]] = {"sqlite": [], "packed": []}
    for repeat in range(repeats):
        order = ("sqlite", "packed") if repeat % 2 == 0 else ("packed", "sqlite")
        for arm in order:
            started = time.perf_counter()
            result = sql_query() if arm == "sqlite" else packed_query()
            samples[arm].append(time.perf_counter() - started)
            if result != expected:
                raise RuntimeError("lookup changed during benchmark")
    try:
        index_bytes = db.execute(
            "SELECT SUM(pgsize) FROM dbstat WHERE name='sealed_action_fingerprints'"
        ).fetchone()[0]
    except sqlite3.OperationalError:
        index_bytes = None
    db.rollback()
    return {
        "rows": count, "maximum_sequence": maximum, "prefix_bytes": locator.prefix,
        "sequence_bytes": locator.width, "packed_bytes": size, "sqlite_table_bytes": index_bytes,
        "build_seconds": build_seconds, "read_and_format_admission_seconds": admission_seconds,
        "queries": len(probes), "repeats": repeats,
        "query_samples_seconds": samples,
        "query_medians_seconds": {
            arm: statistics.median(values) for arm, values in samples.items()
        },
        "exact_row_and_candidate_match": True,
        "notes": [
            "Packed index holds its complete byte buffer in RAM; SQLite uses normal page cache.",
            "Warm hit/random probe comparison; excludes original identity and evidence decoding.",
            "dbstat physical table pages, if supported, exclude the rest of the candidate DB.",
            "Packed format validation is NOT authentication; no storage authority change.",
            "A sidecar currently adds bytes; savings require a separately validated replacement.",
        ],
    }


def compare(
    root: Path, pairs: int = 10000, repeats: int = 5, *, synthetic_rows: int | None = None,
) -> dict[str, Any]:
    if not 1 <= repeats <= 9 or not 1 <= pairs <= 50000:
        raise ValueError("invalid comparison size")
    if synthetic_rows is not None and not 1 <= synthetic_rows <= 1000000:
        raise ValueError("invalid synthetic size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=root) as scratch:
        directory = Path(scratch)
        candidate = directory / "candidate.db"
        if synthetic_rows is None:
            from marketworld.benchmarks.profile import run_profile
            from marketworld.storage.hybrid_direct import build_hybrid_direct
            from marketworld.storage.hybrid_recovery import recover_hybrid

            source = directory / "source.db"
            run_profile(source, pairs=pairs)
            with closing(sqlite3.connect(source)) as db:
                head = db.execute(
                    "SELECT head_sequence FROM runs WHERE run_id=?", (_RUN,),
                ).fetchone()[0]
            build_hybrid_direct(source, candidate, _RUN, through_sequence=head,
                                compact=True, codec="zstd")
            if not recover_hybrid(candidate)["verified"]:
                raise RuntimeError("source candidate recovery failed")
        else:
            rng = random.Random(731)
            with closing(sqlite3.connect(candidate)) as db:
                db.execute(
                    "CREATE TABLE sealed_action_fingerprints("
                    "run_id TEXT NOT NULL,fingerprint BLOB NOT NULL,sequence INTEGER NOT NULL,"
                    "PRIMARY KEY(run_id,fingerprint,sequence)) WITHOUT ROWID"
                )
                db.executemany(
                    "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                    ((_RUN, b"x" * 8 if i <= 3 else rng.getrandbits(64).to_bytes(8, "big"), i)
                     for i in range(1, synthetic_rows + 1)),
                )
                db.commit()
                db.execute("VACUUM")
        with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
            report = _compare(db, directory / "locator.bin", repeats)
        report.update({
            "workload": "synthetic" if synthetic_rows is not None else "v10-matched",
            "candidate_database_bytes": candidate.stat().st_size,
        "process_peak_rss_bytes": _rss_peak_bytes(),
            "python": platform.python_version(), "os": platform.system(),
            "sqlite": sqlite3.sqlite_version,
        })
    (root / "packed-locator.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=10000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--synthetic-rows", type=int)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats,
                             synthetic_rows=args.synthetic_rows), indent=2))


if __name__ == "__main__":
    main()
