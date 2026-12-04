"""Fresh unanalysed fingerprint index: paired SQL-plan scale regression."""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from typing import Any

from marketworld.storage.action_locator import action_fingerprint
from marketworld.storage.evidence_reader import LOCATOR_BATCH_ROWS


def compare(rows: int = 900_000, repeats: int = 5) -> dict[str, Any]:
    if not LOCATOR_BATCH_ROWS <= rows <= 1_000_000 or not 1 <= repeats <= 10:
        raise ValueError("invalid locator benchmark size")
    count = LOCATOR_BATCH_ROWS
    slots = ",".join("(?,?)" for _ in range(count))
    queries = {
        name: (
            f"WITH wanted(fp,sequence) AS (VALUES {slots}) "
            "SELECT COUNT(*) FROM wanted w "
            f"{join} sealed_action_fingerprints a "
            "ON a.fingerprint=w.fp AND a.sequence=w.sequence AND a.run_id=?"
        )
        for name, join in (("legacy", "JOIN"), ("bounded", "CROSS JOIN"))
    }
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE sealed_action_fingerprints("
            "run_id TEXT NOT NULL,fingerprint BLOB NOT NULL,sequence INTEGER NOT NULL,"
            "PRIMARY KEY(run_id,fingerprint,sequence)) WITHOUT ROWID"
        )
        db.executemany(
            "INSERT INTO sealed_action_fingerprints VALUES(?,?,?)",
            (("run", action_fingerprint("buyer", str(i)), i + 1) for i in range(rows)),
        )
        db.commit()
        samples: dict[str, list[float]] = {name: [] for name in queries}
        plans = {}
        rng = random.Random(42)
        for index in range(repeats):
            keys = rng.sample(range(rows), count)
            params: list[bytes | int | str] = []
            for key in keys:
                params.extend((action_fingerprint("buyer", str(key)), key + 1))
            params.append("run")
            for name in (("legacy", "bounded") if index % 2 == 0 else ("bounded", "legacy")):
                sql = queries[name]
                plans[name] = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
                started = time.perf_counter()
                result = db.execute(sql, params).fetchone()[0]
                samples[name].append(time.perf_counter() - started)
                if result != count:
                    raise RuntimeError("locator mappings differ")
        if not any(
            "SEARCH a " in step and "fingerprint=?" in step and "sequence=?" in step
            for step in plans["bounded"]
        ):
            raise RuntimeError("bounded query does not seek full primary key")
    medians = {name: statistics.median(times) for name, times in samples.items()}
    return {
        "sqlite": sqlite3.sqlite_version, "index_rows": rows, "keys_per_batch": count,
        "repeats": repeats, "query_plans": plans, "median_seconds": medians,
        "speedup": medians["legacy"] / medians["bounded"],
        "exact_match": True, "samples_seconds": samples,
        "scope": "in-memory synthetic locator query, not end-to-end recovery",
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=900000)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.rows, args.repeats), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
