"""Fixed-width locator query experiment using the V10 table and fingerprint function."""

import json
import platform
import sqlite3
import statistics
import time
from contextlib import closing

from marketworld.storage.action_locator import action_fingerprint
from marketworld.storage.compact_locator import DDL, RANGE_INDEX_DDL, RANGE_LOCATOR_SQL


def measure(history: int, delta: int = 5000) -> dict[str, object]:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(DDL)
        db.executemany(
            "INSERT INTO sealed_action_fingerprints VALUES ('run',?,?)",
            ((action_fingerprint("buyer" if i % 2 else "seller", f"action-{i}"), i)
             for i in range(1, history + delta + 1)),
        )
        db.commit()
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        before_pages = db.execute("PRAGMA page_count").fetchone()[0]
        db.execute(RANGE_INDEX_DDL)
        after_pages = db.execute("PRAGMA page_count").fetchone()[0]
        queries = {
            "baseline": RANGE_LOCATOR_SQL.replace(
                "WHERE run_id",
                "INDEXED BY sqlite_autoindex_sealed_action_fingerprints_1 WHERE run_id",
            ).replace(",fingerprint", ""),
            "candidate": RANGE_LOCATOR_SQL,
        }
        params = ("run", history + 1, history + delta)
        answers = {name: db.execute(sql, params).fetchall() for name, sql in queries.items()}
        if answers["baseline"] != answers["candidate"] or len(answers["candidate"]) != delta:
            raise RuntimeError("locator query results differ")
        arms = {}
        for name, sql in queries.items():
            opcodes = 0

            def progress() -> int:
                nonlocal opcodes
                opcodes += 1
                return 0

            db.set_progress_handler(progress, 100)
            db.execute(sql, params).fetchall()
            db.set_progress_handler(None, 0)
            arms[name] = {
                "plan": [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)],
                "vm_steps_lower_bound": opcodes * 100,
            }
        if "sealed_fingerprints_by_sequence" in str(arms["baseline"]["plan"]):
            raise RuntimeError("baseline selected the candidate index")
        samples: dict[str, list[tuple[float, float]]] = {name: [] for name in queries}
        for repetition in range(6):
            for name in list(queries)[::1 if repetition % 2 == 0 else -1]:
                wall, cpu = time.perf_counter(), time.process_time()
                db.execute(queries[name], params).fetchall()
                samples[name].append((time.perf_counter() - wall, time.process_time() - cpu))
        return {
            "history_locators": history, "new_locators": delta, "arms": arms,
            "wall_median_seconds": {k: statistics.median(s[0] for s in v)
                                    for k, v in samples.items()},
            "cpu_median_seconds": {k: statistics.median(s[1] for s in v)
                                   for k, v in samples.items()},
            "added_page_bytes": (after_pages - before_pages) * page_size,
            "exact_rows": True,
        }


def main() -> None:
    print(json.dumps({
        "scope": "in-memory query only, warm cache, six alternating samples",
        "baseline_commit": "d37503eb173f05a406235bf7890fcee241e94610",
        "sqlite": sqlite3.sqlite_version, "python": platform.python_version(),
        "system": platform.system(),
        "samples": [measure(history) for history in (25000, 100000, 250000, 500000, 1000000)],
    }, indent=2))


if __name__ == "__main__":
    main()
