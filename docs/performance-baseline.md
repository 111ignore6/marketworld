# Performance and storage baseline

## Purpose

The baseline profiler measures the same deterministic matched-order workload through:

1. the in-memory `ExperimentRun` market path; and
2. the durable `RunManager` + SQLite participant gateway.

The difference helps separate matching/ledger cost from gateway and persistence cost. The profile also measures hash-chain verification, full restart recovery, Python-traced peak allocations, process peak RSS where available, and the main database/WAL/SHM file sizes.

## Run locally

Requires the project's normal Python 3.12 environment.

```bash
python -m marketworld.benchmarks.profile --pairs 1000
```

To retain the database for inspection, supply a path that does not already exist:

```bash
python -m marketworld.benchmarks.profile --pairs 10000 --database ./profile.sqlite3 --json-output ./profile.json
```

The profiler refuses to overwrite an existing database.

## Workload

Each matched pair consists of:
- one resting sell order from the seller participant;
- one crossing buy order from the buyer participant;
- one resulting trade.

The profile uses one instrument, two participants, integer price units, zero fees, one logical tick, and deterministic identifiers. It records per-action latency samples and reports nearest-rank P50/P95/P99/max.

## Automated baseline

The `performance-baseline` GitHub Actions workflow runs 1,000 matched pairs on a fixed GitHub-hosted Ubuntu runner for pushes to `work/**`. It prints the JSON report and uploads it as a workflow artifact.

GitHub-hosted measurements are useful for comparing commits on the same runner class, but are not a substitute for a local Windows profile on the target deployment machine. Always compare like-for-like environments and workload sizes.

## Storage interpretation

The report distinguishes:
- SQLite allocated pages;
- main database, WAL, and SHM file sizes while the connection is open;
- file sizes after passive WAL checkpoint;
- file sizes after the store closes and truncates WAL;
- incremental main-database bytes per action and per trade.

The per-action figure is a workload-specific average, not a universal fixed record size. Schema/index overhead is included in the baseline database allocation and excluded from the incremental delta.

## Measurement limits

- Python `tracemalloc` does not include native SQLite allocations.
- Process peak RSS is platform-dependent and is omitted when the standard library cannot report it.
- This is a synthetic matched-order workload; resting-book-heavy, cancellation-heavy, multi-instrument, event-heavy, and long-duration scenarios need separate profiles.
- The profiler measures the current implementation; it does not claim that any performance target has been achieved.
