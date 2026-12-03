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


## S0/S1 complete (first fixed-order screening)

[dcb3c062 / 46732580328](https://github.com/111ignore6/marketworld/actions/runs/46732580328), jobs 142947694309 (10k), 142947693873 (100k), both passed 395 tests/15 optional skips/1 warning. SQLite 3.46.1, PostgreSQL 16.16, MySQL 8.4.13, DuckDB 1.5.6. Both scales: all six typed tables, counts, point lookups, aggregate results and native V10 semantic recovery exact. No independent live writer adaptation.

| Actions | Engine | Import s | Events/s | P95 group ms | 544 point queries ms | Aggregate ms | Reported allocation B |
|---:|---|---:|---:|---:|---:|---:|---:|
| 10000 | SQLite | .170799 | 58589.48 | 2.013 | 6.110 | 1.655 | 3268608 |
| 10000 | PostgreSQL | .551838 | 18133.93 | 8.416 | 97.061 | 1.525 | 13122583 |
| 10000 | MySQL | .767683 | 13035.32 | 16.298 | 169.722 | 4.485 | unreliable 196608 |
| 10000 | DuckDB | 22.898040 | 437.02 | 326.430 | 602.310 | 1.923 | 4730880 |
| 100000 | SQLite | 1.738217 | 57534.23 | 2.159 | 7.239 | 22.363 | 32808960 |
| 100000 | PostgreSQL | 7.360257 | 13587.43 | 11.496 | 102.360 | 10.084 | 60333079 |
| 100000 | MySQL | 6.003359 | 16658.51 | 8.569 | 199.732 | 52.680 | unreliable 1703936 |
| 100000 | DuckDB | 266.046413 | 375.90 | 354.608 | 2970.896 | 2.657 | 33042432 |

Source native V8/V10 10k bytes 3198976/1433600, V10 build/recover .425733/.682412s; 100k bytes 32632832/13938688 (57.29% reduction), build/recover 4.980612/8.227211s. Native representations separate from normalized import. All results are one sample per scale, not cross-platform or statistically controlled rankings.

MySQL information_schema data_length/index_length estimates severely underreport apparent evidence volume and must not be ranked as physical file size. 737ec431 workflow adds MySQL database directory apparent/allocated bytes, full server data-dir apparent size and before/after Docker memory snapshots printed and artifacted; not peak resource telemetry. Dedicated disposable service DB only.

## DuckDB ingestion follow-up

bcdd7ee6 [46733762389](https://github.com/111ignore6/marketworld/actions/runs/46733762389), both 395 tests passed; parameterized multi-row INSERT replaces executemany, same group 128 and exact constraints/evidence. At 10k DuckDB 13.376171s /748.12 events/s versus prior 22.898040s; at 100k 144.306899s /693.02 events/s versus prior 266.046413s. Both scales exact. Across runner differences, not controlled attribution. Other 100k throughput in same repeat SQLite59682.47/PG17839.05/MySQL17340.25 events/s. Do not treat DuckDB's inefficient per-row ingestion as its inherent maximum.

c83c7b2a introduces optional column-vector parameter binding (one list per typed column, equal-length side-by-side UNNEST), no new dependencies, preserves transaction group and checks. Existing multi_values default remains. Paired comparison `python -m marketworld.benchmarks.duckdb_ingest_compare --workdir runtime/duckdb-compare` uses the same V8 source and two reverse-order repetitions of executemany/multi_values/column_vectors; all six tables, point and aggregate checks per sample. [46734703105](https://github.com/111ignore6/marketworld/actions/runs/46734703105) pending at first doc write. Do not claim new method speed until actual report.

## Embedded KV screening (LMDB vs SQLite)

66edad14/b3755b54 adds `python -m marketworld.benchmarks.kv_lab --workdir runtime/kv-lab --pairs 50000`; optional LMDB only, no server or default dependency. Both backends use identical native typed row encoding, collision-free length-prefixed primary keys, action/token unique secondary keys, atomic group of timeline+fills+head fence. Initial V8 rows omit previous_hash in newer versions; corrected fence to use actual prior committed event_hash from the already semantically verified source, not the omitted field. Reopen, decode and compare all six tables and all index mappings, count and head, point lookup and duplicate-key rollback. Static metadata copied once, not an online adapter; no crash/power-loss certification. SQLite WAL/FULL and LMDB sync/metasync on, writemap/map_async off. 128 MiB map limit, file length and allocated bytes separate; map limit is not RAM. No rank comparison to normalized relational imports.

[b3755b54 / 46734280540](https://github.com/111ignore6/marketworld/actions/runs/46734280540) Ubuntu job142953775555 success, 397 passed/15 skip/1 warning, both sizes exact row/index/head/rollback. Windows job142953776279 failed mypy because stat_result.st_blocks unavailable; 130d4ff7 changes allocated-byte reporting to null when unavailable, rerun [46734828282](https://github.com/111ignore6/marketworld/actions/runs/46734828282).

| Actions | Engine | Events/s | P95 group ms | 544 point ms | Full verify s | File bytes |
|---:|---|---:|---:|---:|---:|---:|
| 10000 | SQLite KV | 34304.56 | 3.398 | 11.562 | .363561 | 5292032 |
| 10000 | LMDB | 26755.38 | 21.639 | 6.505 | .245113 | 8724480 |
| 100000 | SQLite KV | 26211.12 | 14.383 | 13.766 | 3.587407 | 52981760 |
| 100000 | LMDB | 37678.42 | 4.033 | 6.600 | 2.430938 | 87576576 |

100k Linux LMDB +43.75% throughput, -52.06% total point time, +65.30% file length vs SQLite KV. At 10k LMDB slower import; tradeoff, not promotion. File sizes include sidecars at measurement time, Linux allocated bytes LMDB 8720384/87572480. One fixed-order sample at each scale; multiple read transactions per identity point lookup included in timing. Windows actual allocation not measured until rerun; separate size semantics. Next repeat/rotate group-size and concurrency profiles, add redb/RocksDB only with same contract, then select any live-writer candidate.


### Verified follow-up results

c83c7b2a [46734703105](https://github.com/111ignore6/marketworld/actions/runs/46734703105), job142955274337 succeeded, 398 passed/15 skips/1 warning, same source 10k actions and two reverse-order repeats. All typed data and query checks passed. DuckDB median seconds executemany18.088172, multi_values12.457735, column_vectors12.287718; 1.452x and 1.472x vs executemany. Column binding only 1.36% shorter than multi_values; no reason to mandate it yet, default stays multi_values. Both batch methods are substantially better than row calls but still not competitive for this online-like small-transaction import. Consider a separate large analytical ingestion profile; don't change transaction contract to manufacture improvement.

130d4ff7 [46734828282](https://github.com/111ignore6/marketworld/actions/runs/46734828282) Ubuntu job142955731087 passed398/15skip/1warning; repeat 10k SQLite KV/LMDB 36392.86/37170.11 events/s, 100k31483.88/37187.94 events/s (+18.12%), same retained files52981760/87576576B at100k. No rotated order yet. Windows job142955731770 in progress at handoff. Default quality46734827998 passed389/24 skips/1warning. Physical MySQL 10k directory measurement [46734378944](https://github.com/111ignore6/marketworld/actions/runs/46734378944), job142954128141 succeeded: initially4096B apparent/allocated; after22548480B apparent/22556672B allocated, excludes shared service files/logs. This confirms 196608B information_schema stats were not meaningful capacity. 100k directory measurement pending. No production dependency or migration.


### Windows LMDB follow-up completed

130d4ff7 / [46734828282](https://github.com/111ignore6/marketworld/actions/runs/46734828282), Windows job142955731770 succeeded, 398 passed/15 optional skips/1 warning. 10k SQLite KV/LMDB events/s45242.26/58381.44; 100k27041.80/50256.73 (+85.85%). 100k point totals15.152/9.044ms. Exact row/index/head/rollback on both OS. Windows LMDB apparent file bytes134225920 for BOTH scales (128 MiB map plus lock file), whereas Linux file lengths8724480/87576576; allocated bytes unavailable on Windows, don't equate map reservation/file length to physical usage or RAM. SQLite KV remains5292032/52981760 B. LMDB attractive for lookup/atomic group performance but not a demonstrated capacity winner; fixed-order sample, no production adoption.

### Embedded candidates for the same durability contract

The official [redb repository](https://github.com/cberner/redb) describes a pure-Rust embedded KV engine under MIT or Apache-2.0. The [RocksDB overview](https://github.com/meta/rocksdb/wiki/RocksDB-Overview) documents an embedded C++ engine with point/range reads and multiple durability options. A bounded StorageLab comparison should feed both engines the existing normalized event/locator/head groups and validate atomic publication and exact recovery before timing. For RocksDB, include flushed WAL, compaction output, peak space, and tail pauses in the reported cost. For redb, record page growth and sustained read-transaction effects. Neither adapter was measured in this iteration, and the selected Windows shell did not expose a native build toolchain.

#### Fjall 3.x candidate (added 2026-12-03)

Add Fjall to the embedded-engine screen. Its current upstream documentation
describes a Rust LSM key-value engine with cross-keyspace atomic semantics,
optional serializable transactions, built-in LZ4, and optional key-value
separation. Cross-keyspace atomic writes make it a relevant candidate for a
single evidence/locator/head publication group; the design also gives a direct
comparison with the existing RocksDB and LMDB arms. These upstream properties
are candidate-selection evidence only, not MarketWorld durability or speed
results. See the [Fjall API documentation](https://docs.rs/fjall/latest/fjall/)
and [upstream repository](https://github.com/fjall-rs/fjall).

The next screen should use the same typed keys and values as the existing KV
lab, sync the complete group before returning success, and verify reopen,
duplicate-key rollback, process-exit recovery, exact evidence, and all index
mappings. Measure steady-state bytes, journal and compaction workspace,
tail latency, memory, build time, binary or wheel size, and Windows/Linux
behavior. Fjall remains an isolated candidate: no product dependency or
backend change until it passes that contract and beats SQLite on a workload
that reflects MarketWorld's actual mixed writes and lookups.

### RocksDB raw-key adapter

The optional StorageLab RocksDB arm uses [RocksDict](https://github.com/rocksdict/RocksDict)
with raw keys and values. The single lab writer stages each group, checks duplicate
keys against both the pending group and the database, then publishes it as a single
WriteBatch with WAL enabled and synchronous writes. The batch includes the head fence,
rows and locators. Reopen verification checks exact typed bytes, lookup, and an aborted
duplicate-key batch. Final file measurement separately times WAL sync and memtable flush.
It does not force manual compaction or include a compaction steady-state measurement.

The Windows smoke passed for SQLite, LMDB and RocksDB. This host's LMDB 3.0.0 binding
failed to open the test directory under a non-ASCII temporary path, so the local smoke
used an ASCII temporary directory. The dual-platform workflow runs 10k in forward and
reverse engine order and a 100k screening sample. Reports are published as CI artifacts.

### Process exit around KV publication

The three StorageLab adapters now share a subprocess regression. The child exits
without closing the engine immediately before or after group publication. On reopen,
the parent checks that the event, action locator, and head are absent together before
commit and present together after commit. Windows local verification passed for all
three adapters with an ASCII temporary directory. In the RocksDB before-commit case
the buffered group has not yet been sent to WriteBatch. This test covers process exit,
and leaves in-commit interruption and power-loss certification open.

### RocksDB compaction measurement

After the ordinary flush and file measurement, the RocksDB arm now separately times
manual full-range compaction. The report includes process CPU and wall time, logical
SST/WAL/other file lengths before and after, and maximum directory length observed
by a 10 ms sampler. A zero interior sample count means only the endpoints were
observed. These samples do not establish an allocation or peak bound. Exact reopen
verification runs after compaction. The three-engine local regression passed.

### Verified dual-platform RocksDB screening

GitHub run [46875791984](https://github.com/111ignore6/marketworld/actions/runs/46875791984)
passed on Ubuntu and Windows at bf9ba83. All six samples passed typed evidence,
reopen, point checks and rollback. At 100k actions the SQLite / LMDB / RocksDB
rates were 23,087 / 36,592 / 33,268 events/s on Ubuntu and
20,652 / 24,932 / 30,554 on Windows. At 10k the relative ordering within each
OS remained the same after reversing all engine positions.

The 100k logical sizes in SQLite / LMDB / RocksDB order were
52.98 / 87.58 / 15.57 MB on Ubuntu and 52.98 / 134.23 / 15.57 MB on Windows.
RocksDB sizes include its post-flush files with engine compression, and Windows
LMDB includes mapped file length. These numbers compare the tested engine
configurations and do not support a byte-for-byte allocation or live-writer ranking.
This run precedes the explicit compaction profiler and later process-exit regression.
[Archived reports](storage-lab-rocksdb-ci-46875791984.json).

The default-flush compaction measurements from dual-platform
[run 46876214423](https://github.com/111ignore6/marketworld/actions/runs/46876214423)
completed all exact-reopen checks. Manual compaction returned in 0.4–0.5 ms across
all six samples with zero interior samples, so these results do not measure a
multi-file rewrite peak. Use the new RocksDB-only forced-flush experiment to produce
multiple SSTs before compaction. It disables automatic compaction during import,
forces a flush after the selected group interval, includes flush time in import
wall time, and reports it separately. The lab reports pre/post SST counts.
A local Windows smoke with 512 actions reduced nine SSTs to one, with 18.2 ms
elapsed and exact reopen verification. This stress configuration is separate
from the cross-engine throughput screening.

The Ubuntu forced-flush job in
[run 46877101888](https://github.com/111ignore6/marketworld/actions/runs/46877101888)
passed exact reopen and rollback checks at 10,000 actions. At commit 16d71e7,
10 SSTs became one in 19.8 ms. Logical directory bytes were 1,656,149 before,
2,705,375 at the sole interior sample, and 1,617,125 after. Thus endpoint file
sizes miss at least 1,049,226 B of observed transient workspace for that run.
Eight groups per forced flush was the configured interval; forced flushes took
28.4 ms in total. The single interior sample does not bound the maximum.
[Ubuntu report](storage-lab-rocks-compaction-ubuntu-46877101888.json).

The Windows forced-flush arm of run 46877101888 also passed. It merged 10 SSTs
into one in 24.5 ms, with 1,647,790 B before, 1,648,672 B at the interior sample,
and 1,607,894 B after. Its single 10 ms sample captured less transient space than
Ubuntu's, so the difference does not establish a platform peak ratio.
[Windows report](storage-lab-rocks-compaction-windows-46877101888.json).

### Current Windows optional-engine screen (2026-12-03)

The optional `storage-lab` packages were installed in the repository virtual
environment only. A 10,000-action KV screen with 128-action groups, exact typed
evidence verification and rollback checks measured SQLite, LMDB and RocksDB at
38,909, 46,306 and 48,122 events/s. P95 group times were 3.23, 3.01 and 2.45 ms.
Retained file lengths were 5,292,032 B, 134,225,920 B and 1,594,963 B. Windows
did not report allocated-byte counts; the LMDB file length includes its 128 MiB
map reservation. These adapters use a static normalized KV format and do not
run MarketWorld matching or semantic recovery. RocksDB's speed and compact files
justify continued evaluation, with forced-flush/compaction peaks treated as a
separate resource cost. LMDB improved this screen's throughput but not retained
file length.

DuckDB 1.5.6 passed typed-row and query checks, but the current transactional
import path performed poorly for this event workload. At 10,000 actions,
`multi_values` took 130.44 s versus SQLite's 0.161 s in the same StorageLab
screen; DuckDB retained 4,730,880 B versus SQLite's 3,268,608 B. A separate
2,000-action, two-repeat method comparison measured DuckDB import medians of
27.79 s for `executemany`, 26.20 s for `multi_values`, and 26.33 s for
`column_vectors`; all preserved typed evidence. The fastest method was only
1.06x faster than the slowest. DuckDB point queries took about 1.5 s for 544
keys while its aggregate query took about 1.3 ms. The same SQLite sample took
about 5.1 ms for 544 point queries and 1.4 ms for the aggregate. Keep DuckDB as
an analytical archive candidate; this evidence does not support it as the live
event store or a write-path optimization. These are local screens, not a
cross-platform durability or production ranking.

On Windows, the optional LMDB lab resolves a non-ASCII parent directory through
its NTFS short-path alias because the installed `python-lmdb` binding cannot
open this path directly. If the volume does not expose an ASCII 8.3 alias, the
lab fails with an explicit path error. This is a benchmark-adapter constraint;
it does not add LMDB to the product or change the SQLite runtime path.

### Zstandard dictionary screen (2026-12-03)

A held-out dictionary screen used the same synthetic 10,000-action V13 long-ID
file (11 sealed blocks, 21 compressed range payloads). The first seven blocks
trained each dictionary; the final four blocks were held out. Plain Zstd-19
payloads occupied 822,311 B. A 512 B dictionary yielded a 0.29% held-out
payload saving and 0.21% net saving when its bytes were included in the total;
an 8 KiB dictionary saved 0.48% on the held-out payloads but made the full
payload-plus-dictionary total 0.03% larger. All candidates round-tripped
exactly. These gains are too small and too workload-specific to justify
versioned dictionary storage; no production format changed. The source file is
1,351,680 B, so even the 512 B candidate saves only about 1.7 KiB at this scale.
See [machine-readable results](storage-lab-zstd-dictionary-20261203.json).

### Vortex and Parquet cold-archive screen (2026-12-03)

Three alternating local repetitions used the same synthetic 10,000-action
long-ID V8 database and all six archive tables, preserving SQLite NULL/integer/
text/blob classes and comparing every restored cell. Storage Next's verified
`.mwn` archive was 1,926,526 B. Parquet with Zstd-19, dictionary encoding and
4,096-row groups was 2,171,619 B (+12.72%); Vortex 0.96.0's default writer was
2,303,985 B (+19.59%). Relative to the 6,782,976 B source database, those files
were 71.60%, 67.98% and 66.03% smaller respectively. The result does not
support either columnar format as a storage-size replacement for this archive.

Median Parquet write/read-and-exact-check times were 0.445/0.079 s; Vortex was
0.064/0.073 s. Storage Next took 1.121 s for archive creation plus its full
restore verification, so these timings do not have equal validation depth and
do not establish a speedup. The Parquet/Vortex arms checked typed table
round-trips, not event hash-chain and semantic recovery. Vortex's official
Python guide describes its API as evolving; its scan/random-access performance
and 100k/million behavior remain unmeasured here. Keep both as cold-archive
research candidates, not live transactional stores. See
[machine-readable results](storage-lab-columnar-20261203.json), the [Vortex
Python API](https://docs.vortex.dev/api/python/), and [Apache Parquet
documentation](https://parquet.apache.org/docs/overview/).

### High-compression codec screen (2026-12-03)

The offline `storage_codec_screen` validates and reads each V13 sealed range,
then compares exact lossless round-trips for Zstandard 19/22, Brotli 11 and XZ
9 extreme on the same 21 payloads. The source database is hashed before and
after and remains unchanged. Zstandard 22 reduced compressed payload bytes by
0.52%; at fixed SQLite overhead this projects to only 4,254 B (0.31%) off the
1,351,680 B file, while encode time rose from 0.137 s to 0.158 s. Brotli 11
saved 0.28% of payload bytes and projected 0.17% off the file, with 2.58 s
encode time. XZ 9 extreme was 1.03% larger than Zstandard 19 and decoded much
more slowly. These results do not justify a new persisted codec or dependency.
The full SQLite rebuild, page reflow and end-to-end recovery were not measured.

Reproduce against an existing synthetic V13 lab file with:

```powershell
python -m marketworld.benchmarks.storage_codec_screen `
  --database runtime\online-v13.sqlite3 `
  --json-output runtime\codec-screen.json `
  --repeats 3
```

See [the machine-readable screen](storage-lab-codec-screen-20261203.json).
The script is an offline research tool; it changes no production format and
adds no mandatory dependency.

### Range layout and repeated-identity screen (2026-12-03)

An additional three-repeat, rotated screen used the same read-only 10,000-action
V8 source and `build_range`'s exact typed source comparison. Increasing range
blocks from 1,024 to 2,048 rows reduced compressed payload bytes by 0.61% and
reduced median build plus exact verification from 1.296 s to 1.173 s. The
projected whole-file saving is only about 0.37% if all other SQLite pages stay
the same. Blocks of 4,096 rows produced nearly the same size; 8,192 and 16,384
did not improve it. The result makes 2,048 rows a worthwhile million-action
CI candidate, but it is too small to change the current default on its own.

The V5 compact-hex columns were also compared with the existing generic
dictionary tag. Dictionary-only encoding increased compressed payload size by
2.75%. Choosing the smaller raw column encoding tied the current form within
two bytes, and compressed to two bytes larger. Zstandard already captures the
repeated participant and instrument values, so this change is not adopted.
The full screen and exact source hashes are in
[`storage-lab-range-layout-20261203.json`](storage-lab-range-layout-20261203.json).

### Minimal perfect hash locator candidate

The next high-upside index candidate is a minimal perfect hash function
(MPHF), especially the Rust [PtrHash implementation](https://github.com/RagnarGrootKoerkamp/PTRHash).
Its repository reports 2.15–3.00 bits per key for selected query/build
variants; these are upstream measurements, not MarketWorld results. An MPHF
maps an immutable key set to dense slots, but an absent key can still map to a
valid slot. A MarketWorld design must preserve exact comparison with original
event evidence. It also needs a slot-to-sequence permutation and some way to
reject most absent keys before reading their evidence. A 24-bit tag plus packed
17-bit sequence would already cost 41 bits/key before the MPHF directory and
metadata, versus 56 bits/key for the current 32-bit fingerprint plus 24-bit
sequence at 128k rows; the possible locator saving is meaningful, but the
expected whole-file saving is much smaller. Shorter tags reduce bytes while
increasing absent-key evidence probes. The segment merge schedule also means
construction time, cumulative write amplification, and P95/P99 lookups matter
as much as the static size.

An isolated PtrHash + BinaryFuse8 prototype is now in
`native/succinct-locator-lab`; it compares DefaultPtrHash and CompactPtrHash,
uses synthetic keys and a checked 64-bit pre-hash, keeps exact 128-bit identity
comparison, and never enters the V10 runtime dependency set. The Windows local
Release screen now covers 100k keys with five repeats and deliberately creates
distinct IDs that collide on the exact 64-bit PtrHash input. All six candidates
passed exact identity checks; PtrHash routed every crafted collision to an
exact check, showing why its MPHF result cannot prove membership. See the
[adversarial screen](storage-lab-succinct-adversarial-100k-windows-20261204.json)
and [research conclusion](storage-mphf-research-2026-12-03.md#100k-windows-adversarial-screen--2026-12-04).
The native CI matrix now covers 10k/100k/1m on Windows/Linux and remains pending
after the next branch push. The screen keeps PtrHash default features disabled
for its same-process `epserde` round trip, so CompactPtrHash uses the `Vec<u32>`
remap variant; the upstream Elias–Fano variant changes the serialized field
type and needs a feature-specific save/reload check before storage comparison.
The screen reports whole-locator bytes, construction, serialization round
trip, and positive/ordinary-negative/adversarial-negative medians plus P95/P99
over 512-key windows. It does not yet measure real SQLite evidence reads,
tag-width trade-offs, segment merge cost, or total database bytes. The epserde
payload is trusted-input and platform-dependent, so only same-process generated
bytes are loaded, external PtrHash artifacts are rejected, and the workflow
retains JSON summaries only.
The general absent-key behavior is documented by the
[BBHash project](https://github.com/rizkg/BBHash#querying-keys-that-are-not-in-the-input-set);
exact original-key verification remains mandatory.

### 32-bit collision budget and exact-identity stress (2026-12-04)

`action_fingerprint(..., digest_size=4)` now has a deterministic real
BLAKE2b collision regression using synthetic IDs. Both action identities are
returned at their own sequences, and a simulated absent identity in that same
bucket returns no match. An all-colliding 4,096-action V13 SQLite candidate
then measured the point-lookup cost of the former 4,096-candidate budget: 25
misses each performed 4,096 exact evidence reads, with 124.625 ms median
latency. The accepted 64-candidate bucket measured 0.473 ms median. The query
budget is now 64; a 4,096-entry bucket fails closed before any event evidence
read (0.028 ms median on this host). Boundary tests cover both 64 and 65 entries
and confirm the over-budget failure is a `SealError`. Full results are in the
[collision-budget report](storage-lab-locator-collision-budget-2026-12-04.json).

The synthetic stress overrides the fingerprint function to create the extreme
bucket; the real collision pair and forced collision storm are separate
checks. The candidate and SQLite lookup path are synthetic and do not establish
an attack rate against BLAKE2b preimages. This change caps query work and keeps
exact identity checks mandatory.

### Sequence-directed segmented-locator verification (2026-12-03)

Anchored V13 extension and recovery already know the exact action sequence they
are verifying. They now binary-search the bounded segment directory by sequence
and probe only that segment; V13's 32-bit fingerprint width is also carried
through both append construction and source comparison. Before this fix, the
anchored path used the default 64-bit digest while appending and searching the
32-bit V13 layout, so this path could fail before certifying a new suffix.

The extended deterministic in-memory screen used 128,000 rows, 113 append
batches, 4 segments, 32-bit fingerprints, and 5 alternating repeats. Both paths
returned exact membership for every key. Median lookup time fell from 3.155 s
when scanning all segments to 1.065 s when routing by known sequence (2.96x).
This excludes SQLite I/O, block decoding, and full sealing, so it is a locator
substep result only. The report is
[machine-readable](storage-lab-segmented-locator-20261203.json); the existing
command reproduces it with `--rounds 64 --batch 2000`.

### Versioned checkpoint compression candidate (2026-12-03)

A read-only screen used both durable checkpoints from the synthetic 10,000-action
V13 long-ID sample. The canonical JSON totaled 706,814 B; the two existing
`zlib-json-v1` blobs totaled 384,787 B. Every candidate decoded to the exact
same checkpoint state, and the source database hash did not change.

| Codec | Two blobs | Change vs zlib | Median encode/checkpoint | Median decode/checkpoint |
|---|---:|---:|---:|---:|
| zlib JSON level 6 | 384,789 B | baseline | 21.56 ms | 2.06 ms |
| Zstandard JSON level 3 | 360,316 B | -6.36% | 9.89 ms | 0.97 ms |
| Zstandard JSON level 9 | 355,883 B | -7.51% | 13.81 ms | 1.00 ms |
| Zstandard JSON level 19 | 306,439 B | -20.36% | 50.97 ms | 0.99 ms |

The writer now selects level 3 when the optional Storage Next Zstandard package
is installed: this sample made it 2.18x faster than zlib while also shrinking
the retained blobs. Older zlib checkpoints remain readable. The new
`zstd-json-v1` blob carries a versioned raw-size header and a checksummed
Zstandard frame; decoding enforces the 64 MiB output/window bound and rejects
trailing data. Stream encoding declares the exact JSON input size, allowing
Zstandard to choose a matching frame window within the reader's 64 MiB bound.
Without the optional package, new checkpoints continue using zlib. Level 19
saves more retained space but costs 2.36x the level-6 zlib encode time, so it
is not the default.

This is a checkpoint-blob result, not a rebuilt SQLite file or full recovery
comparison. It does not establish the 80% file-family gate. The reproducible
screen is `python -m marketworld.benchmarks.checkpoint_codec_screen --database
runtime/online-v13.sqlite3 --json-output runtime/checkpoint-codec.json
--repeats 5`; machine data is in
[`storage-lab-checkpoint-codec-20261203.json`](storage-lab-checkpoint-codec-20261203.json).
