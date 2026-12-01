# StorageLab — database selection and portable backend policy

## Decision and scope

Keep the default distribution free of required database servers, Docker, compilers and separately installed runtimes. SQLite/V10 remains the current development baseline; V8 remains production authority. Optional research engines are not mandatory dependencies. No production migration follows from a microbenchmark.

Phase S0/S1 uses real MarketWorld-generated four-instrument matched trades, one identical V8 source per runner, 10k/100k durable actions (5k/50k fills), event transaction groups of 128. PostgreSQL 16, MySQL 8.4, SQLite and DuckDB run sequentially within the same Linux runner. Service containers are for research CI only. Source generation and native V10 build/recovery are measured separately. Do not rank live matching performance using imported-evidence throughput.

## Common contract

- All six tables from the frozen wire schema: runs, participants, timeline, action_trades, checkpoints, archived_runs. Preserve SQLite dynamic request_hash and response_json storage classes using explicit T/B byte tags; all other text encoded as UTF-8, integer values BIGINT, bytes unchanged, null preserved. Indexed binary keys capped at 512 bytes in this lab. No JSON reserialization.
- Identical primary keys, action identity unique key, participant token hash unique key. SQLite uses WITHOUT ROWID. MySQL uses InnoDB, variable-length binary indexed keys and long BLOB fields; PostgreSQL BYTEA; DuckDB BLOB.
- Copy static metadata once, import ordered timeline groups and corresponding fills in the same transaction. No online head trigger or FK constraints in any import adapter. This is not an implementation of the production writer; the input is an already verified V8 snapshot.
- Reconnect and compare every original typed row of all six tables exactly; bounded event-range reads, count validation rejects extra rows. 512 existing and 32 missing identity point probes; actual instrument-level COUNT/SUM(quantity)/SUM(notional) query compared with source. V10 native build and full semantic recovery separately compared against V8.
- SQLite WAL/FULL, PostgreSQL fsync/on, synchronous_commit/on and full_page_writes/on, MySQL innodb_flush_log_at_trx_commit=1, sync_binlog=1 when binlog enabled and doublewrite ON. DuckDB default ACID explicitly a separate analytical profile, not claimed identical physical durability. No hardware power-loss certification.
- Report import wall time including source reads/serialization, group acknowledgement p50/p95 excluding source fetch, point query/aggregation, reconnect/typed verification. Engine sizes have different scopes: checkpointed local file, PostgreSQL database allocation, MySQL estimated table/index allocation. Service data directory apparent size and container memory snapshots before/after separately reported by CI; not peak RSS or full total cost attribution. Fixed order, one sample per scale, screening only; repeat/rotate order before selecting winners. No deleting necessary evidence or extrapolating a local microbenchmark to full application throughput.

## Run

SQLite-only (no new dependencies):
```sh
python -m marketworld.benchmarks.storage_lab --workdir runtime/lab-local --pairs 5000
```

Optional lab drivers (not included in default install):
```sh
python -m pip install -e ".[storage-lab,storage-next]"
python -m marketworld.benchmarks.storage_lab --workdir runtime/lab-embedded --pairs 5000 --engines sqlite duckdb --include-hybrid
```

For server comparison the operator provides dedicated **empty mwlab_*** databases and credentials via MWLAB_POSTGRES_DSN, MWLAB_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE. No database creation or destructive cleanup by the harness; existing tables refused. The CI workflow automatically provisions disposable services. Never point the lab at production data. Fresh local workspace required. Individual result JSON files survive later engine failures; overall report only on complete verification.

## Next gates

1. Obtain S0/S1 actual reports; correct failures, repeat with rotated order and strict-profile crash/process recovery checks. Add CPU/peak RSS/server log/disk sampling before resource rankings.
2. Add LMDB/redb/RocksDB as separate embedded key-value capability candidates; compare equivalent key/index/atomicity workloads, not bare PUT versus complete SQL transaction. DuckDB stays in analytical track unless online contract passes.
3. Build true pluggable writer candidate only for promising engines; identical market logic, online idempotency, head fencing, checkpoint, replay, and recovery. Independent 1/4/16 run concurrency, repeated samples, then million scale. Keep original evidence correctness gates.
4. Adaptive group commit, patched frame-of-reference, SIMD/native codecs and block-size/dictionary comparison on actual data; new format only after backward readability and exact verification. Merkle commitments require trusted anchor and do not substitute semantic replay.
5. Portable package gate: clean Windows VM without preinstalled Python/database/Docker, offline launch, run scenario, restart/recover, inspect results, no forced servers. Package size and idle/active resource budget measured. No promotion or new mandatory runtime before these gates.

Status: first implementation submitted; S0/S1 CI initialized, initial Ruff and mypy issues fixed in 5eddf1a3/dcb3c062. Verify latest jobs before publishing results.

## Initial acceptance update

Pinned dcb3c062 default [quality 46732580335](https://github.com/111ignore6/marketworld/actions/runs/46732580335) completed: 388 passed, 22 optional skips (including unavailable DuckDB), 1 warning. The prior line-length and heterogeneous list type errors are fixed. [StorageLab 46732580328](https://github.com/111ignore6/marketworld/actions/runs/46732580328) jobs 142947694309 (10k) and 142947693873 (100k) have passed Ruff/mypy/pytest with research dependencies and entered actual evidence comparison at last inspection. Do not infer speed rankings until reports are complete. The native baseline workflow at dcb3c062 also succeeded. Default package remains server-free.
