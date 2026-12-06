# Performance and storage baseline

**Current interpretation:** Storage Next is the approved primary development direction. The records below are historical, version-specific baselines; consult [the current contract](storage-next.md) and [SN0 measured comparison](iteration-storage-next-2026-12-01.md). The 705,668 / 1,412,424-byte Zstd measurements are timeline/trade projections, not complete archives or online database measurements.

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


## First measured sample and streaming-recovery comparison

A 1,000 matched-pair run (2,000 participant actions and 1,000 trades) was executed on GitHub-hosted Ubuntu, 2 vCPUs, Python 3.12.16, SQLite 3.46.1. The first sample used commit `b3a7993905525e0e2b21699c6bc13ab219f56743`; the streaming implementation used commit `c092f3d954049523690af66aad2479d387438a5b`.

| Measurement | Before streaming | After streaming |
|---|---:|---:|
| Hash verification time | 86.8 ms | 109.9 ms |
| Hash verification Python peak | 2,654,314 B | 6,930 B |
| Full recovery time | 961.8 ms | 1,244.7 ms |
| Recovery Python peak | 9,280,299 B | 2,069,855 B |
| Durable gateway throughput | 1,115 actions/s | 1,042 actions/s |

The streaming change reduced traced auxiliary memory during hash verification by approximately 99.7%, and recovery traced peak by approximately 77.7%. It also removed the full-history trade map, the recovery-time timeline tuple, the per-action receipt lookup, and the in-memory cache of every historical receipt.

**Important:** this sample demonstrates a substantial memory reduction, not a speed improvement. The single-run timings were slower after the change and are not sufficient to distinguish implementation overhead from shared-runner variance. Larger repeated profiles are being added before making throughput claims. The market's actual reconstructed state, active orders, participants, reservations, and accounting state still consume memory proportional to the simulated world.

For this workload, the main database grew by approximately 1,794,048 bytes across 2,000 actions (about 897 bytes/action). The WAL reached approximately 4.17 MB while the connection was open and was truncated on store close. This is a workload-specific observation, not a universal storage rate or a proof of the 1 GB project budget.


## Schema v3 storage correction

The initial schema declared `UNIQUE(run_id, participant_id, action_id)` on the timeline and also created an explicit non-unique `timeline_by_action` index over the exact same columns. SQLite already creates a unique index for the constraint, so the explicit index duplicated index storage and imposed redundant write maintenance on every timeline action.

Schema v3 removes the redundant index. Existing schema-v2 databases are migrated by dropping it; the unique constraint remains the authoritative idempotency index. The migration runs incremental vacuum after dropping the index so free pages can be reclaimed when the database was created with incremental auto-vacuum enabled.

This is a safe physical-layout optimization: it does not remove timeline records, alter event payloads, change hash calculations, or weaken the uniqueness constraint. The profiler will measure the resulting per-action storage delta.


## Timeline append query reduction

Timeline append previously read the next sequence with a `MAX(sequence)` query and then read the previous hash with a second descending lookup. The append path now reads both values in one descending primary-key lookup. This removes one database read per timeline append without changing sequence assignment, hash-chain inputs, transaction boundaries, or evidence format.


## Compact receipt serialization

The participant gateway no longer calls recursive `dataclasses.asdict` on every action receipt and then discards fields already stored in timeline columns. It constructs the compact response directly and converts only the normalized fill fields that must be written to `action_trades`. This avoids recursively copying the receipt's trade tuple and omits null optional fields from response JSON.

The 1,000-pair / 2,000-action profile measured approximately 749.6 incremental database bytes per action after schema-v3 index removal and compact receipt storage, compared with approximately 845.8 bytes/action before receipt compaction. The 5,000-pair / 10,000-action profile measured approximately 752.4 bytes/action, compared with approximately 865.9 bytes/action before compaction. These correspond to roughly 11–13% lower incremental database growth in these workloads; broader workload families still need measurement.


## Live SQLite storage telemetry

`SQLiteStore.database_stats()` now reports both logical page allocation and actual filesystem sizes for the main database, WAL and SHM files, plus total live bytes and freelist bytes. This prevents the main database page count from being mistaken for the full live disk footprint while WAL is active. In-memory databases explicitly report zero filesystem bytes.


## Hash-chain predecessor storage

The predecessor digest for timeline row `n` is exactly the event digest of row `n-1`. Storing both values duplicates 32 bytes per timeline row without adding independent evidence. New timeline writes therefore leave the legacy `previous_hash` column NULL. Readers derive the predecessor from the preceding row's `event_hash`; the hash calculation itself is unchanged.

For compatibility, verification still checks the stored predecessor on older rows where it is non-NULL. It also explicitly requires contiguous sequence numbers, so deleting a row is detected even when new rows no longer persist the redundant predecessor field. The schema column remains temporarily for backwards compatibility; a future schema migration may remove it after all consumers have moved to the derived representation.


## Integrity boundary after receipt compaction

New action records use hash version 3, binding the run, participant, action ID and request fingerprint to the existing v2 event digest without increasing the digest size or duplicating receipt identity fields. Version 1 and 2 remain readable with their original verification semantics. Old hashes do not retroactively acquire v3 coverage; an independently anchored timeline head is still required to detect suffix truncation or an attacker rewriting the entire chain.

Participant cancellation now checks live order ownership at the exchange boundary under the existing lock. Trusted internal callers can still cancel without a participant principal. Recovery enforces participant ownership for recorded cancellation commands; a legacy accepted unauthorized cancellation fails closed rather than being certified as valid.

## Checkpoint creation and recovery profile

Run a matched workload that writes a checkpoint halfway through the action history and compares two recoveries of the same timeline:

```bash
python -m marketworld.benchmarks.checkpoints --pairs 1000
```

The benchmark creates a valid checkpoint database and a disposable copy. It deliberately corrupts only the checkpoint blob in the copy, forcing that copy to use verified full replay. Both copies retain identical timeline evidence and both recovery paths verify the complete hash chain. The report includes:

- checkpoint creation wall time and Python-traced peak allocation;
- compressed and uncompressed snapshot sizes and compression ratio;
- database file growth around checkpoint creation;
- total recovery time and full hash-chain verification time;
- the number of simulation actions actually replayed;
- exact exported-state equality between checkpoint recovery and full replay.

To retain both databases and write a JSON report:

```bash
python -m marketworld.benchmarks.checkpoints --pairs 10000 --workdir ./checkpoint-profile --json-output ./checkpoint-profile/report.json
```

The work directory must be empty or not yet exist. The full-replay copy is intentionally corrupted and must never be used as a real experiment database.

**Interpretation (historical implementation):** this first profile was collected before durable checkpoint journal externalization, so its snapshot included the complete accounting journal. Checkpoint recovery still performs a full hash-chain verification and validates the prefix timeline's registration/status envelope; reducing action replay therefore does not imply the same reduction in total startup time. The later externalized-journal implementation and its 100k measurements are documented below. No historical timeline or journal evidence is deleted by this benchmark.

## Checkpoint profile sample — 2026-12-01 (pre-externalization)

Two consecutive GitHub-hosted CI samples were collected on Ubuntu, 2 vCPUs, Python 3.12.16 and SQLite 3.46.1 (performance-baseline runs [#108](https://github.com/111ignore6/marketworld/actions/runs/46468957972) and [#109](https://github.com/111ignore6/marketworld/actions/runs/46468994846)). The second commit changed tests only; the benchmark implementation and workload were unchanged.

Each profile checkpoints halfway through the matched-order history. Its full-replay copy contains the identical timeline but has only the checkpoint blob deliberately corrupted, forcing verified full replay. All four recovery comparisons produced exactly equal exported run state.

| Workload | Mean checkpoint recovery | Mean full replay | Mean startup reduction | Simulation actions replayed |
|---|---:|---:|---:|---:|
| 1,000 matched pairs (2,000 actions) | 0.634 s | 0.863 s | 26.5% | 1,000 vs 2,000 |
| 5,000 matched pairs (10,000 actions) | 3.436 s | 4.822 s | 28.8% | 5,000 vs 10,000 |

The two individual runs varied: 1,000-pair checkpoint recovery was 0.582–0.685 s (full replay 0.812–0.913 s); 5,000-pair checkpoint recovery was 3.135–3.736 s (full replay 4.479–5.165 s). These are small-sample shared-runner measurements, so the mean is descriptive rather than a performance guarantee.

| Checkpoint cost | 500-pair prefix | 2,500-pair prefix |
|---|---:|---:|
| Creation time across runs | 25.5–33.5 ms | 122.9–208.5 ms |
| Uncompressed JSON | 211,567 B | 1,054,076 B |
| Compressed blob | 6,797–6,800 B | 29,235–29,236 B |
| Compression ratio | 31.1× | 36.1× |
| Allocated SQLite page growth | 8,192 B | 28,672 B |

The database page-growth measurement flushes the WAL before and after checkpoint creation, so an already allocated WAL file cannot hide the additional pages. In this historical pre-externalization profile, the snapshot's compressed size is much smaller than its uncompressed state because the embedded accounting journal contains highly repetitive structured records.

The complete hash-chain verification still runs on both paths. It took 0.115–0.141 s for the 1,000-pair case and 0.586–0.756 s for the 5,000-pair case. Checkpoint recovery also scans the prefix timeline to validate registration, scenario, lifecycle and action envelopes. Therefore, skipping half of simulation action replay reduced total startup time by approximately 26–29%, not 50%.

Checkpoint recovery used more Python-traced peak memory than full replay: approximately 2.11 MB versus 1.40 MB at 1,000 pairs, and 7.52 MB versus 5.22 MB at 5,000 pairs. Snapshot decompression and reconstruction temporarily coexist with the restored market and journal. This is a real trade-off, not a measurement to hide.

The profile demonstrates a useful recovery improvement for this workload, but two CI samples are not enough to set a universal automatic interval. Repeat profiles and more realistic event/order-book workloads are still required. Full-chain verification and prefix validation remain explicit optimization targets; do not weaken evidence checks to improve these numbers.


## 100k durable-action checkpoint with externalized accounting journal

A 50,000 matched-pair run (100,000 durable participant actions and 50,000 trades) was executed on GitHub-hosted Ubuntu, 2 vCPUs, Python 3.12.16 and SQLite 3.46.1 at commit `578024b18fc46f2169f4b9592923183e6f27a96f`. The checkpoint was created after 50,000 prefix actions; recovery replayed the remaining 50,000 actions. The competing full-replay database contained identical timeline evidence and differed only in its deliberately corrupted checkpoint blob.

| Measurement | Externalized checkpoint | Full replay |
|---|---:|---:|
| Recovery time | 27.69 s | 35.19 s |
| Simulation actions replayed | 50,000 | 100,000 |
| Process peak RSS | 153.8 MB | 153.8 MB |
| Python traced peak | 18.81 MB | 18.44 MB |
| Database files | 62.62 MB | 62.75 MB |

The checkpoint was created in 3.045 s with a 1.24 MB Python-traced peak. Its compressed blob was 115,557 bytes (579,843 bytes uncompressed), compared with the pre-externalization 100k-action sample's 272,436 compressed bytes (10,594,093 bytes uncompressed). In those two single-run samples, the durable snapshot's uncompressed representation was approximately 94.5% smaller, compressed blob approximately 57.6% smaller, and creation time approximately 68.4% lower. The earlier and later runs were not repeated as a controlled benchmark series, so these ratios are indicative rather than guaranteed.

Within the externalized run, checkpoint recovery was approximately 21.3% faster than full replay and skipped 50% of simulation actions, while both recovery paths reported the same process peak RSS. The exact exported state matched, including the fully reconstructed accounting journal. The result demonstrates that journal JSON no longer dominates checkpoint size or Python object-tree construction; it does not mean the full history is free. SQLite still stores the timeline and normalized trades, and recovery still verifies the complete hash chain and checkpoint prefix.

The 100k-action workload is intentionally narrow: one instrument and two participants. Small deterministic smoke profiles for multi-instrument, cancellation-heavy and resting-book-heavy shapes are now available in profile v5; these do not yet certify those workload families at long-cycle scale. Event-heavy, high-participant-count, repeated-run and Windows profiles remain outstanding. Do not extrapolate the matched-order database growth or RSS to those workload families.


The same 100k-action profile was repeated at commit `86a7739506199bce738fd649df01b77636483287` on the same runner class. The compressed/uncompressed checkpoint sizes remained 115,566 / 579,843 bytes; checkpoint creation took 3.219 s. Checkpoint recovery took 30.50 s versus 38.16 s for full replay, with 153.96 MB process peak RSS on both paths and exact exported-state equality. Across these two post-change runs, checkpoint recovery took 27.69–30.50 s versus 35.19–38.16 s for full replay. This supports repeatability of the relative startup benefit for this narrow workload, while absolute timings still vary between runner instances.


## Benchmark memory-accounting correction

Checkpoint profile v4 fingerprints the compact exported state (include_journal=False) in both the prepared run and each recovery subprocess. The fingerprint includes the canonical digest of the complete journal, but the profiler no longer materializes a second Python object tree for every historical journal entry merely to compare final states. Exact entry-by-entry journal equivalence remains covered by the durable checkpoint persistence tests. This keeps benchmark overhead from dominating the memory profile at million-action scale.


A third run at commit `ecd9644fea0fe7627d98558e53aad3484fd2004f` produced a 115,558-byte compressed / 579,843-byte uncompressed snapshot in 2.964 s. Checkpoint recovery took 28.64 s versus 35.02 s for full replay; it replayed 50,000 rather than 100,000 actions and produced the exact same compact exported state and journal digest. Process peak RSS was 100.46 MB for checkpoint recovery and 99.21 MB for full replay on this runner. Across the three post-change runs, checkpoint recovery was 27.69–30.50 s and full replay 35.02–38.16 s. Peak RSS varied from roughly 100 to 154 MB across runner instances, so use repeated same-run comparisons rather than a single absolute RSS value.


## Representative market-shape profiles — profile v5

The general profiler now supports four deterministic workload shapes. The purpose is to stop treating a single fully matched order flow as a proxy for every market workload.

Run one shape:

```bash
python -m marketworld.benchmarks.profile --pairs 1000 --workload matched
python -m marketworld.benchmarks.profile --pairs 1000 --workload resting
python -m marketworld.benchmarks.profile --pairs 1000 --workload cancel
python -m marketworld.benchmarks.profile --pairs 1000 --workload multi
```

| Shape | Operations per pair | Expected fills | Market state at end |
|---|---:|---:|---|
| `matched` | 1 ask + 1 crossing bid | 1 | Orders fully matched |
| `resting` | 1 ask | 0 | All asks remain open |
| `cancel` | 1 ask + 1 cancel | 0 | All posted asks are cancelled |
| `multi` | 1 ask + 1 crossing bid | 1 | Matched flow distributed across four instruments |

The `pairs` parameter means matched pairs for `matched` and `multi`, resting orders for `resting`, and order/cancel pairs for `cancel`. Therefore action counts differ by design: `resting` records N actions; the other shapes record 2N actions.

Every profile runs through both the in-memory engine and the durable SQLite participant gateway. It validates expected positions, reservations, market revision, trade count, hash-chain integrity and post-restart account state. Reports include P50/P95/P99 action latency, Python-traced action/recovery allocations, SQLite object/page sizes, WAL/SHM/main-file sizes and incremental bytes per action.

The performance CI runs 1,000 units of each shape and a 5,000-pair matched profile, alongside the checkpoint recovery profiles. These are regression/smoke profiles, not long-cycle certifications. In particular, a 1,000-order resting-book run does not establish the memory ceiling for hundreds of thousands of live orders. Larger shape-specific runs, scenario-heavy tests and Windows measurements remain required.


### First workload-matrix CI sample

The profile-v5 workload matrix completed on GitHub-hosted Ubuntu with 2 vCPUs, Python 3.12.16 and SQLite 3.46.1. These are single-run smoke measurements, useful for identifying differences between shapes but not for declaring a performance winner.

| Shape | Durable actions | Fills | Instruments | SQLite growth / action | Gateway throughput | P95 action latency | Recovery | Process peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Matched 1k | 2,000 | 1,000 | 1 | 352.26 B | 1,250 actions/s | 1.026 ms | 1.280 s | 30.38 MB |
| Resting 1k | 1,000 | 0 | 1 | 294.91 B | 1,770 actions/s | 0.618 ms | 0.431 s | 29.52 MB |
| Cancel 1k | 2,000 | 0 | 1 | 333.82 B | 2,141 actions/s | 0.594 ms | 0.669 s | 30.72 MB |
| Multi 1k | 2,000 | 1,000 | 4 | 362.50 B | 1,256 actions/s | 1.021 ms | 1.315 s | 30.18 MB |
| Matched 5k | 10,000 | 5,000 | 1 | 356.76 B | 1,235 actions/s | 1.040 ms | 6.680 s | 37.94 MB |

All five profiles passed their invariants, hash-chain verification and restart recovery checks. The resting profile ended with 1,000 live asks and 1,000 units of seller inventory reserved; the cancellation profile ended with no remaining seller reservations. The four-instrument profile distributed 1,000 matched pairs across the four books.

The current sample suggests the matched workload's incremental database growth is stable around 353–357 bytes/action at these sizes. The multi-instrument shape is slightly higher in this sample, while resting-book actions are smaller because they create no normalized fill rows. This does not establish a universal per-action storage rate: identifiers, fills, cancellations, scenario events, index page splits and order-book state all affect the result.

At this size, SQLite WAL reached approximately 4.13–4.17 MB while the connection was open, even though the final main database files were below 4 MB. Always inspect main database, WAL and SHM together; the final closed-file footprint is not the same as peak live disk use.

The next scale gate is the separate one-million-durable-action checkpoint/recovery profile. Larger resting-book, cancellation and multi-instrument profiles still need long-cycle measurements.


### 10k workload-shape and 100k checkpoint stress sample

The expanded `long-cycle-stress` workflow passed on GitHub-hosted Ubuntu, 2 vCPUs, Python 3.12.16 and SQLite 3.46.1 (run [#46509394248](https://github.com/111ignore6/marketworld/actions/runs/46509394248)). It ran a 100,000-action matched checkpoint/replay comparison plus 10k resting, cancel and four-instrument multi profiles.

| Shape | Durable actions | Fills | Instruments | SQLite growth / action | Gateway throughput | P95 latency | Recovery | Process peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Resting 10k | 10,000 | 0 | 1 | 294.91 B | 1,532 actions/s | 0.695 ms | 4.94 s | 51.94 MB |
| Cancel 10k | 20,000 | 0 | 1 | 345.50 B | 1,834 actions/s | 0.669 ms | 7.62 s | 53.42 MB |
| Multi 10k | 20,000 | 10,000 | 4 | 373.56 B | 1,180 actions/s | 1.079 ms | 14.27 s | 50.99 MB |

All three profiles passed account/reservation invariants, hash-chain verification and restart recovery. The resting workload retained 10,000 open asks and 10,000 units of reserved seller inventory; the cancellation workload ended with zero reserved seller quantity; the multi workload distributed 10,000 matched pairs across four books.

The 100,000-action matched profile produced the following recovery comparison:

| Measurement | Checkpoint recovery | Full replay |
|---|---:|---:|
| Recovery time | 60.16 s | 77.44 s |
| Simulation actions replayed | 50,000 | 100,000 |
| Hash-chain verification | 8.36 s | 8.48 s |
| Process peak RSS | 97.38 MB | 97.29 MB |

Checkpoint creation took 6.08 s. The compressed snapshot was 115,562 bytes (579,843 bytes uncompressed), with 118,784 bytes of allocated SQLite page growth. Both recovery paths returned the exact same exported state at market revision 100,000. In this one shared-runner sample, checkpoint recovery reduced total recovery time by approximately 22.3% while replaying half as many simulation actions. Absolute timings vary by runner; the full hash chain remains verified on both paths.

These results extend the narrow matched-order baseline, but do not certify hundreds of thousands of simultaneously resting orders, high participant counts, event-heavy scenarios, multi-run concurrency or Windows performance.


### 100k matched workload: SQLite object-space breakdown

The same 100k-action long-cycle artifact reports `dbstat` page usage for the checkpointed database. The object totals closely match the approximately 35.6 MB main database footprint.

| SQLite object | Allocated bytes | Approx. share |
|---|---:|---:|
| `timeline` table | 24,158,208 B | 67.9% |
| `action_trades` table | 5,767,168 B | 16.2% |
| Timeline idempotency unique index | 5,492,736 B | 15.4% |
| `checkpoints` table | 122,880 B | 0.3% |
| All remaining objects | 24,576 B | 0.1% |

This confirms that checkpoint blobs are no longer a material storage driver for the measured matched workload. The dominant targets are the timeline row representation, normalized fill representation, and idempotency index. They serve distinct correctness contracts and must not be removed to improve a headline size number.

The next storage investigation should measure the marginal cost of repeated textual fields and identifiers in these three objects. Candidate experiments include compact event/metadata representation and integer dictionary references for participant/instrument identifiers, each behind a versioned schema migration with exact old/new read equivalence tests. The idempotency uniqueness guarantee, normalized trade evidence, and full hash-chain verification must remain intact. Do not implement a schema change until the one-million-action artifact confirms the same cost distribution at larger scale.

## Storage Next SN1 full logical archive baseline

Code fc7af115, [CI 46573170453](https://github.com/111ignore6/marketworld/actions/runs/46573170453), actual JSON artifact 15451445675. Same source: 10,000 durable actions, 5,000 fills, 10,004 timeline rows, 2 participants, no checkpoint or archived-run rows, 3,354,624 B DB. Old ZIP 975,100 B / 1.902 s create+verify; .mwn 707,407 B / 2.714 s create+verify / 2.314 s independent restore+verify. Restored DB 3,354,624 B; exact original rows checked on creation, verified true. 27.45% smaller than old ZIP. New creation includes extra restore and row equality, old standalone restore not timed. Not a million-action, staging peak, Windows or hot-store benchmark. See iteration-storage-next-sn1-2026-12-01.md.

## Storage Next native bit kernel paired baseline

Linux CI 46574667128 / job 142394047750, tested code cee8b63: 229 passed / 1 warning; 23 Rust-mode archive/codec tests passed. Artifact 15452372134 read. Five alternating paired runs, same read-only source, 10,000 actions / 5,000 fills / 15,004 total rows. Python median export 121.455 ms, verified decode 62.681 ms; Rust 120.096 ms / 62.113 ms. Both 705,489 bytes and identical stream SHA-256. Roughly 1.12% and 0.91% lower time: not a material end-to-end speedup. Separate cProfile Python self time: row_input_bytes 85.930 ms, _column 71.110 ms, len 52.153 ms, Reader.take 46.471 ms, _scalar 40.224 ms, isinstance 37.081 ms, _read_scalar 34.082 ms. These instrumented samples are not wall-clock benchmark measurements. Bit loops are not dominant. Keep native opt-in; next native design should process whole columns/blocks with fewer crossings and eliminate duplicate row-budget scans, then compare full archive and recovery stages.

## Storage Next whole-block native baseline

Linux measured code bfdbd19; CI 46575564367 job 142397059768; artifact 15452222580. Default quality 46575564365: 212 passed / 21 optional skips / 1 warning; Linux native 233 passed / 1 warning and 23 Rust-mode专项 tests. 10k actions, 5k fills, 15,004 rows, same snapshot, five rotated samples. Each projection identical SHA-256 and 705,461 bytes. Median Python 86.481/48.346 ms export/decode; Rust-bit 81.359/48.052 ms; Rust full block 51.851/8.509 ms (1.67x export and 5.68x decode throughput). Complete archive/restore single samples on same source: Python 1.430/1.246 s, Rust-bit 1.435/1.220 s, Rust full 1.353/1.194 s; all 707,221 B, all table manifests and verified restores equal. No assertion of stable whole-restore speedup; database construction, integrity verification and replay remain. Profiling Rust self time: row_input_bytes 35.95 ms, _batches 22.93 ms, encode_columns 12.77 ms, decode_columns 3.42 ms (instrumented separate sample). Next optimize full restore stages and batched database operations rather than isolated bit functions.

## Full restore stages and cross-platform native baseline

Previous effba80 cross-platform CI 46575906882 passed; artifacts 15452269806 (Linux) and 15452418949 (Windows) inspected. Five paired projection samples, all original decoded rows/types and stream digests equal within each platform. Python/full Rust median export 106.183/62.307 ms Linux and 162.206/102.622 ms Windows; decode 62.070/10.313 ms Linux and 107.580/15.981 ms Windows. Wheel compressed sizes 213081 B Linux and 123223 B Windows. These are wheel bytes, not installed footprint or toolchain. Full archive and restore on each platform verified, single samples only.

Current 5932faa Linux native CI 46589295976 job 142442856330, artifact 15457724784 inspected. Default quality 46589296124: Ruff/Mypy passed (39 files), 215 passed/21 optional skips/1 warning. Linux native 236 passed/1 warning, explicit Rust archive/codec 26 passed. Same 10k actions/5k fills: all three projection streams 705721 B, equal digest, exact decoded rows/types. Five rotating repeats Python 86.087/53.459 ms, rust-bit 88.122/53.770 ms, full Rust 54.706/8.976 ms (export/decode). Single complete archive/restore for all three modes: 707475 B, verified; Python 1.65934/1.31827 s, rust-bit 1.54615/1.34490 s, Rust 1.45050/1.30275 s. Rust stages: manifest 0.219 ms, decode_insert_commit 156.795 ms, pre_recovery_evidence 61.574 ms, integrity_and_recovery 1017.905 ms, post_recovery_evidence 65.280 ms; other overhead ~0.98 ms. Integrity/recovery is 78.14% of total; must split further into SQLite integrity/FK, hash-chain verification, checkpoint reconstruction and simulation replay. Do not interpret cross-run single samples as before/after causal improvement. No same-machine legacy/current comparison yet.

## Paired recovery comparison

代码 3ba255b，基础 quality 46592771539：Ruff/Mypy 40 files，220 passed / 21 optional skips / 1 warning。固定 baseline 5bd11f4 vs candidate 3ba255b，同源 20k durable actions / 10k fills、四标的、五次交替、独立子进程，[recovery-comparison 46592771659](https://github.com/111ignore6/marketworld/actions/runs/46592771659) success；artifact 15459554002 实际读取。中位恢复 1.79793577→1.743191656 s（-3.04%），hash 0.198532915→0.197189804 s，十次完整 export_state（含 journal）fingerprint 13668b30429918b3393a011d9271c3c7fbb1f25cd8a7ff1863b409a59769b880 一致。恢复计时不含 open/状态摘要。hash 约占 11.3%，进一步关注其他恢复路径。五对样本不足以宣称普遍收益或百万级承诺。

## Detailed recovery stages

3ba255b Linux 原生 CI 46592771491 artifact 15460401053 已读取；Linux/Windows workflow 总体成功，完整实验 46592771525、普通性能回归 46592771589 均成功。10k actions / 5k fills 的 Rust full archive 707244 B；独立 restore 1.102050 s，verified。分解（单次）：manifest 0.183 ms，decode_insert_commit 138.319 ms，pre evidence 54.881 ms，SQLite integrity/FK 9.743 ms，hash_chain 97.275 ms，recovery_other 745.558 ms，post evidence 53.896 ms；剩余约 2.2 ms 为未计入细阶段的开销。recovery_other 占总 67.65%，包括初始化、checkpoint 和 replay；并非纯撮合。哈希链占 8.83%，SQLite integrity/FK 占 0.88%。不可跨 runner 将 1.102s 与上轮 1.303s 解释为因果提速。三路投影字节相等，705483 B；Python 74.276/45.197 ms，Rust full 47.778/8.153 ms 写入/读取中位，五轮。

## Typed snapshot verified baseline

Previous 42620be: quality 46593864035, recovery comparison 46593864032, long-cycle 46593864018 and performance 46593864023 succeeded. Actual artifacts 15460369107/15459759750/15461190675 inspected. Paired recovery 20k actions/10k fills, four instruments, five alternating fresh subprocesses: 3.524848596→2.478579824s median (-29.68%, 1.422x throughput); hash 0.390288→0.390474s; full state fingerprint unchanged. 100k single instrument matched checkpoint profile (tracemalloc enabled): 33,079,352 B checkpointed DB; checkpoint/full recovery 24.515835/26.380414s, peak RSS 95,064,064/93,749,248 B, full exported state digest equal. 10k matched gateway profile: 1563.47 durable actions/s, in-memory 32229.91 actions/s, DB 3,354,624 B after close. These different workload and measurement scopes must not be compared directly. No million-scale Storage Next certification.

## Prepared ledger commit paired baseline

Code 2c8e4ea. Quality 46595274753: Ruff/Mypy (40 files), 230 passed / 21 optional skips / 1 warning. Recovery comparison 46595274846 and ordinary performance 46595274789 success. Actual paired artifact 15460684149 inspected. Fixed baseline 42620be; same synthetic source 20k durable actions / 10k fills, four instruments; five alternating fresh subprocesses, full journal-inclusive state fingerprint equal across all runs. Recovery median 1.520956005→1.437258034 s (-5.503%, 1.0582x throughput); baseline samples [1.518027,1.556188,1.520956,1.519256,1.528486], candidate [1.541319,1.437258,1.418354,1.441691,1.433399], four of five pairs improved. Hash median 0.281541258→0.280226662 s. Independent profiling confirms settle_trade calls 10,000 (previous profile 20,000), journal append 10,002 (previous 20,002), preview_trades 20,000 calls / self 0.282744 s, heapq.heappop 327,900 calls. Profiling overhead not wall time. Historical writer 20590925 schema6/200 actions→V8→.mwn verified, original hashes and state unchanged. Long-cycle 46595274862: completed/success at report update; artifact not inspected. No controlled live gateway speed comparison, no cross-run causal comparison, no million-scale claim.

## Confirmed Storage Next scale, reclaim and hybrid results

Retrieved actual GitHub Actions workflow and job logs during this iteration; prior documents had left these gates pending. [Scale 46598854220](https://github.com/111ignore6/marketworld/actions/runs/46598854220), code 9890ef3. Single Linux sample per shape, Python default with Zstd; 100k durable actions, 50k fills, six-table archive + independent restore + full state fingerprints equal.

| Shape | Source/restored DB bytes | Full archive bytes | B/action | Archive+verification (s) | Independent restore+verification (s) | Sampled workspace peak bytes |
|---|---:|---:|---:|---:|---:|---:|
| matched | 34369536 | 6995236 | 69.95236 | 16.450945 | 13.429075 | 89804944 |
| multi (4 instruments) | 35037184 | 7040826 | 70.40826 | 18.665466 | 14.987199 | 83965904 |

Jobs 142474996449/142474996610; 20k resting and 20k cancel workflow jobs also success (not newly quantified here). Peak sampled logical workspace bytes are lower-bound measurements including retained intermediate files, not a hard disk quota; no current 1m certification. [Reclaim 46600052908](https://github.com/111ignore6/marketworld/actions/runs/46600052908) both OS success, Linux log job 142478722690: 10k multi actions, V8 source 3522560 B -> reclaimed main 53248 B, two independently verified .mwn copies 723356 B each, retained total 1499960 B, full state equal. No actual operator evidence deleted.

[Hybrid 46607532612](https://github.com/111ignore6/marketworld/actions/runs/46607532612), code b5e989c, jobs 142504036315 / 142504035869: both platforms Ruff/Mypy and 294 passed / 15 optional skips / 1 warning. 10k durable actions, 90% sealed, full retained candidate file includes locator and VACUUM. Multi 3522560 -> 1531904 B (-56.51%); cancel 3383296 -> 1568768 B (-53.63%); exact six-table digests and recovered state match. Linux build/rehydrate 0.449/0.660 s multi and 0.341/0.480 s cancel; Windows 0.647/0.930 and 0.506/0.688 s respectively (single sample, not paired). Original source, verification copy and staging excluded from retained file numbers. [Reference-world 46607532519](https://github.com/111ignore6/marketworld/actions/runs/46607532519) success including external example; default quality 46607532504 288 passed /21 optional skips /1 warning.

## Direct recovery and compact exact fingerprint index

Code a586752, [advanced CI 46612329120](https://github.com/111ignore6/marketworld/actions/runs/46612329120), actual jobs 142520443452 (Linux) and 142520443789 (Windows) completed success. Both 317 passed /15 skips /1 warning. Default quality 46612328886 311 passed /21 skips /1 warning. Four-instrument matched 10k actions, 90% prefix, checkpoint retained, 5 rotating/paired samples, exact full recovered states and raw lookup rows equal. Short/long (128-character SHA-512 hex) action IDs are separate synthetic workloads; compare layouts within each, not across runners. Physical files identical on both platforms.

| ID workload | V8 bytes | V9 text index DB bytes | V10 fingerprint DB bytes | V9 index bytes | V10 index bytes |
|---|---:|---:|---:|---:|---:|
| short | 3198976 | 1515520 | 1388544 | 421888 | 294912 |
| long | 5939200 | 3485696 | 2293760 | 1482752 | 294912 |

V10 additional retained-file saving vs V9: 126976 B (8.38%) short, 1191936 B (34.20%) long. Long exact index object shrinks ~80.11%. Original IDs retained in compressed evidence. Not whole experiment/dependency/peak disk certification.

| OS / IDs | V8 recover median s | V9 recover median s | V10 recover median s | V9 544-point sample median s | V10 544-point sample median s |
|---|---:|---:|---:|---:|---:|
| Linux short | .876313 | 1.273039 | 1.297836 | .074049 | .138626 |
| Linux long | .878943 | 1.296536 | 1.323615 | .137732 | .259793 |
| Windows short | .466310 | .665996 | .680266 | .061649 | .113442 |
| Windows long | .496468 | .705273 | .719443 | .123656 | .227613 |

Recovery timing includes normal semantic recovery/hash verification/fingerprint; V9/V10 additionally verify locator. Fresh connections, shared process/warm OS cache; no live throughput claim. Direct V9 removes rehydration disk requirement but is currently ~42–48% slower than V8 in these measurements. V10 point path initially ~84–89% slower than V9. **Do not promote V10 as default.** ff4e14f removes duplicate verified original-row lookup, adds one-point-call regression, retest separately. Investigate direct recovery's repeated block scans and per-row Python/SQL overhead; retain all correctness checks. These results justify distinct compact-vs-latency candidates rather than optimizing only bytes.

## Point-read follow-up and million-scale certification

Actual cross-platform rerun [46613201085](https://github.com/111ignore6/marketworld/actions/runs/46613201085), f4c539f, jobs 142523476993/142523477544: both success, 318 passed /15 optional skips /1 warning; four-trial batch smoke 4 scored. Five alternating 544-point samples (512 earliest hits, 32 misses) on the same 10k candidate, fixed duplicate verified-row read:

| OS / IDs | V9 median lookup s | V10 median lookup s | V8 recovery s | V9 recovery s | V10 recovery s |
|---|---:|---:|---:|---:|---:|
| Linux short | .067422 | .069970 | .651047 | .945950 | .952052 |
| Linux long | .120515 | .122395 | .642244 | .943819 | .949713 |
| Windows short | .115927 | .119654 | .983401 | 1.479414 | 1.519679 |
| Windows long | .237411 | .219423 | .988629 | 1.516136 | 1.540648 |

The V10 lookup penalty is now small in this paired workload (Linux +3.78% short/+1.56% long; Windows +3.21% short/-7.58% long). These are same-run layout comparisons, not direct across-run speedup measurements. Direct hybrid recovery remains slower; no online authority change.

Initial million-action certification e8a51855 run 46614923134: single four-instrument short-ID source, 500,000 fills, full .mwn archive, separate V8 restore, V9/V10 90%-prefix variants, direct recovery fingerprints all compared with live source. No tracemalloc on generation; every 128th pair sampled for latency. 9 fresh subprocesses with 100 ms workspace sampling (visible logical lengths, lower bound), per-stage RSS where available. Decimal thresholds: cold 100/70 MB, candidate V9 200 MB/V10 stretch 150 MB, direct V9 <=60 s/V10 stretch <=30 s, durable 5k/10k actions/s, sampled lab peak <=1 GB. Correctness failure aborts; performance misses remain explicit in report. Lab holds source, cold, restored and both hybrid variants simultaneously; lab disk target differs from retained one-layout cost. At handoff quality passed; scale still running, no final result available.

Optimization f319695: exact locator verification batches at most 128 original identities using CTE VALUES and indexed join, maintains cardinality, exact full identity collision checks, hot duplicate detection and read snapshot. 100,000-key independent in-memory SQLite 3.46.1 microbenchmark on the development container, five alternating samples: scalar median 0.223306169 s, batch 0.086017308 s (61.48% less time, 2.60x lookup-verification throughput). EXPLAIN QUERY PLAN shows primary-key lookup per wanted row. This only measures SQL/driver verification substep on synthetic short keys, not end-to-end hybrid recovery. New project CI pending; do not apply to the pinned million baseline.

## Locator batching follow-up

[CI 46615268051](https://github.com/111ignore6/marketworld/actions/runs/46615268051), f319695, jobs 142530660427/142530659728: both success, 322 passed /15 optional skips /1 warning. The 10k advanced benchmark after batched verification (same-run comparisons, not controlled cross-commit speedups):

| OS / IDs | V8 recovery s | V9 recovery s | V10 recovery s | V9 lookup s | V10 lookup s |
|---|---:|---:|---:|---:|---:|
| Linux short | .859264 | 1.203791 | 1.354051 | .074499 | .076761 |
| Linux long | .875152 | 1.241168 | 1.388040 | .125297 | .127970 |
| Windows short | .512257 | .721565 | .813953 | .065901 | .067431 |
| Windows long | .479156 | .691822 | .766423 | .132339 | .120998 |

Exact evidence tests pass, but no isolated paired across-commit end-to-end improvement established; hybrid recovery still slower. In particular the V10 cost relative to V9 needs further analysis. The million certification 46614923134 pinned to e8a51855 was still in progress at this handoff; no final scale result was available.

fc5c81e removes a redundant registration-only full prefix scan during checkpoint journal reconstruction for a read-only verified hybrid snapshot. Cache at most 4096 registration sequence/ID pairs for one run, discard on verification failure/start, fall back to the original scan on overflow. Every event hash, locator proof, checkpoint and semantic validation remains mandatory. Test checks cached/fallback output and call counts against V8; end-to-end improvement not yet measured.

## First completed one-million-action certification

Pinned e8a51855, [run 46614923134](https://github.com/111ignore6/marketworld/actions/runs/46614923134), job 142529397388, [JSON artifact 15472011287](https://github.com/111ignore6/marketworld/actions/runs/46614923134/artifacts/15472011287). Ubuntu, Python 3.12, Python block kernel, Zstd, four instruments, short IDs, 500,000 matched pairs / 1,000,000 durable actions / 1,000,007 timeline rows, two retained checkpoints. Ruff/Mypy success and 319 passed /15 skips /1 warning. All six archive table digests and all four recovered states match live fingerprint (including journal digest). Correctness passed; performance gates are separate.

| Stage / representation | File bytes | Wall seconds (worker) | Peak RSS bytes |
|---|---:|---:|---:|
| V8 generation | 331878400 | 312.455017 | 266833920 |
| Full archive + verification | 71276189 | 146.374356 | 314093568 |
| Independent archive restore + verification | 331878400 | 120.267372 | 309735424 |
| V9 clone/seal/VACUUM | 147443712 | 64.846205 | 41693184 |
| V10 compact build | 132980736 | 277.616602 | 287993856 |
| V8 direct recovery + fingerprint | — | 88.542904 | 283959296 |
| Restored V8 recovery + fingerprint | — | 88.750905 | 283930624 |
| V9 direct recovery + fingerprint | — | 129.045431 | 276910080 |
| V10 direct recovery + fingerprint | — | 137.403414 | 270131200 |

Gateway loop 244.436314 s, 4091.045 actions/s, 7814 sampled latency observations, p50/p95/p99 227044/289230/383075 ns; explicit checkpoint 23.218594 s. Archive 71.276189 B/action. Cold <=100 MB passes, <=70 MB misses; V9 <=200 MB and V10 <=150 MB pass. Recovery and gateway targets miss. Sampled lab peak 1,483,641,936 B (during clone/seal/VACUUM); archive/restore stages each ~1.070 GB. The peak includes retained comparison copies, temporary journals, and visible staging. Not an allocated disk measurement or one-run steady-state cost. Max stage RSS 314093568 B, no hard system-wide memory quota. Windows million scale not yet certified.

Archive restore breakdown: decode/insert/commit 27.987s, integrity + recovery 71.090s (hash chain 20.561s, other recovery 48.706s, integrity/FK 1.741s), pre/post logical digests 10.359/10.829s. Focus on recovery algorithm and repeated scanning, checkpoint costs, write throughput and scratch size rather than further shaving a few MB of archive first. This is a single sample of a synthetic workload, not a formal service latency SLA.

Follow-up 6c085ab [CI 46616583586](https://github.com/111ignore6/marketworld/actions/runs/46616583586) passed on both OS, 326 passed /15 skips /1 warning (Linux log 142535150052). Private live-order and registration-cache changes verified; no isolated paired cross-commit speedup claimed.

New candidate e7f5dd6 directly constructs a single-run V9 from source without full clone/delete/VACUUM. 6f1a99f merges raw evidence verification into one block scan and introduces same-source clone vs direct build profiler; 100k Linux/Windows run 46634399136 pending at handoff. 38278d8 switches *private fresh archive restore* from WAL to DELETE rollback journal, FULL sync; unchanged production writer. Tests and measurements pending for these newer changes; do not count predicted savings in million baseline.

## Direct construction, journal digest and second million gate

[100k direct-build comparison 46634399136](https://github.com/111ignore6/marketworld/actions/runs/46634399136), 6f1a99f, Linux job 142596984551 and Windows job 142596985001 both successful, 335 passed /15 skips /1 warning. Same 100k-action /50k-fill source (32,632,832 B), 90% prefix, fresh process per stage. Additional peak is sampled workspace bytes minus bytes already present at stage start, not a disk allocation measurement.

| OS | Clone additional peak B | Direct additional peak B | Clone build s | Direct build s | Clone final B | Direct final B |
|---|---:|---:|---:|---:|---:|---:|
| Linux | 73737920 | 15528388 | 5.161713 | 4.706907 | 14655488 | 15527936 |
| Windows | 73561496 | 15524290 | 6.707010 | 5.483505 | 14651392 | 15523840 |

~79% less sampled additional disk, 8.81%/18.24% less build time (one sample per OS), ~6% larger final direct candidate. All raw evidence and direct recovered state equal. Recovery clone/direct 11.334943/11.325993s Linux, 10.424263/10.443241s Windows. No same-run recovery gain from construction alone. Private restore DELETE/FULL policy regression and prior reclaim/native workflows 46634722443/46634469098 succeeded; no isolated full-scale archive peak delta yet.

e038494 replaces Python token-by-token journal digest encoding with CPython native per-entry canonical JSON and fuses hashing into externalized ledger reconstruction. Same exact v1 SHA-256 input, no accumulated journal JSON and no duplicate traversal for validation. Default quality 46635834305 passed (334 passed /21 skips /1 warning), long-cycle stress 46635834318 succeeded. Local independent representative dictionary-only microbenchmark (20k entries, five alternating pairs, same digest): legacy median .715527858s, native encoder .228741946s (~3.13x, -68.03%); includes generating representative records, not whole recovery or project-native Rust. Project benchmark journal_digest_compare measures actual JournalEntry generation and both hash functions.

085b8fe adds explicit direct V10 construction from V8 (full raw event/fill/metadata and fingerprint locator count/mappings/collision uniqueness verified). Forced collision and ordinary exact roundtrip tests, default quality 46636101704 success. No intermediate V9 copy, no conversion VACUUM or repeated V9 semantic certification. V10 retained size and time still require scale result.

e870c715 second million-action certification [46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125), pinned source, same 1m/500k short-ID workload, Zstd/Python kernel, same original nine-stage correctness/performance gates, direct V9/V10 from V8, isolated restore rollback journal, journal digest optimization. Both clone/direct small nine-stage smoke tests; 100k actual JournalEntry digest paired profiler before full scale. All comparison files retained and total sampled lab peak still includes duplicate representations; also report additional stage peak relative to initial workspace. New workflow running at handoff, no second million results yet.

## Fenced durable gateway append comparison

947f58e0 [gateway-probe-compare 46642358899](https://github.com/111ignore6/marketworld/actions/runs/46642358899), jobs 142624525817/142624526280. Both OS 359 passed/15 optional skips/1 warning, exact live/recovered state fingerprint equal across all samples. Four-instrument matched workload, 20,000 durable actions per sample, three alternating pairs, same current SQLite durability and compact response encoding. Baseline forces record_action known_absent=False through a benchmark wrapper; fast path uses the gateway's prior identity miss plus expected-head transaction fence and the existing unique constraint. Small wrapper overhead is included in baseline, not a pure across-commit timing. No changes to stored v4 hash bytes or schema.

| OS | Double-probe median s | Fenced append median s | Baseline actions/s | New actions/s |
|---|---:|---:|---:|---:|
| Linux | 9.176447147 | 7.915371608 | 2179.492747 | 2526.729128 |
| Windows | 4.924541500 | 4.846986200 | 4061.291797 | 4126.275416 |

Relative throughput +15.93% Linux / +1.60% Windows. Different CI machines, no direct comparison to prior million runner; not a 5k/s or 10k/s gate pass. Regression tests explicitly reject missing expected head, stale head and unexpected duplicate insertion without altering prior evidence; normal storage idempotency API unchanged. Recovery comparison, long-cycle and hybrid CI at 947f58e0 also succeeded. Common revision-only response now hashes exactly reconstructed canonical JSON from compact bytes; empty fills use canonical "[]". Independent JSON text-formation microbenchmark on container, 100k revision-only records, five alternating pairs with identical SHA-256: generic json.dumps median .179200793s, direct formatted text .011887103s. This isolates formatting, excludes compact varint encode/decode and actual gateway; do not treat ratio as project performance.

## Incremental sealed prefix candidate

4ab265ac / 7f05558a / d19c3b8d / 89ea47fa adds an isolated same-head V9/V10 extension API, keeps old blocks byte-identical, encodes only newly sealed range, validates existing hot rows against V8 before deletion, verifies complete catalog coverage, committed head, typed raw events/fills, locator and integrity within one transaction, no VACUUM. Initial regression failed because the first predecessor belongs to sealed history, corrected to verify existing prefix anchor and exact range; subsequent lint/type fixes applied. New cross-platform comparison [46643246952](https://github.com/111ignore6/marketworld/actions/runs/46643246952) at 89ea47fa compares 100k actions, 50% ->90% existing extension vs direct rebuild. Reports retained file size/free pages and wall time, not disk peak; full verification still scans history. No incremental speed/space improvement claimed until results. Second million run 46636191125 still in scale stage at handoff.

## Second complete million-action run and V10 scale regression

[e870c715, run 46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125), job 142603200186, all nine stages completed and original six-table/archive and four-representation live-state fingerprints matched (1m actions/500k fills/1,000,007 events; four instruments, short IDs, Zstd/Python block kernel). Quality 343 passed/15 skips/1 warning; actual 100k JournalEntry paired digest speedup 2.46958x. Direct V9/V10 construction and isolated restore DELETE/FULL enabled. No fenced gateway append from later commits in this run.

| Stage | File bytes | Worker seconds | Peak RSS bytes |
|---|---:|---:|---:|
| Generate V8 | 331878400 | 325.499747 | 266399744 |
| Full archive + verification | 71284196 | 120.771314 | 284938240 |
| Archive restore + verification | 331878400 | 89.084141 | 268169216 |
| Direct V9 build | 156336128 | 43.246157 | 55992320 |
| Direct V10 build | 139284480 | 1041.283073 | 55947264 |
| V8 recovery | — | 49.283460 | 284254208 |
| Restored V8 recovery | — | 47.273235 | 284307456 |
| V9 direct recovery | — | 68.038485 | 266108928 |
| V10 direct recovery | — | 1233.614046 | 264622080 |

Gateway loop 300.777312s /3324.718849 actions/s, sampled p50/p95/p99 132925/196267/344193 ns (7814 samples); checkpoint 8.484961s. Max stage RSS 284938240 B; total sampled workspace peak 1030744909 B; V9/V10 build additional peaks 156382768/139331120 B. Archive stage peak 735112750 B; restore 735114189 B. The experiment retains all five representation files; retained file bytes alone sum to 1030661604 B, so <=1GB total lab peak cannot be achieved without reducing retained bytes or explicitly changing the lab retention protocol (not a single run storage limit). Cold 100MB and hybrid capacity gates pass; 70MB cold stretch, durable throughput, recovery and total peak gates miss. V9 recovery 129.045->68.038s, checkpoint 23.219->8.485s, archive restore 120.267->89.084s, total peak 1.484->1.031GB across different CI environments; not controlled cross-commit causation. V10 catastrophic scale regression, despite exact state. Do not promote.

Root cause independently reproduced on fresh SQLite 3.46.1 900k fingerprint rows: unfenced JOIN chooses SEARCH a USING PRIMARY KEY (run_id=?) and scans large locator index per 128-key batch; CROSS JOIN forces bounded wanted outer loop, SEARCH a USING PRIMARY KEY (run_id=? AND fingerprint=? AND sequence=?). Same exact counts. Local five alternating samples median .132135569s -> .000296842s (~445x) for synthetic in-memory query only. 1bd46ec7 fixes both text/fingerprint sealed and hot batch SQL without new indexes/statistics or format changes. [Locator-scale 46702998999](https://github.com/111ignore6/marketworld/actions/runs/46702998999), jobs142841380997/142841380607 both 369 passed/15 skips/1 warning; real project benchmark 900k fresh in-memory fingerprint keys, 128/sample, five alternating samples: Linux .131699132 -> .000256039s (514.37x); Windows .133327 -> .0002298s (580.19x). Exact counts and full-key plan verified. Query substep only, not full restore. Third pinned million run [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748), 16c3c1e4, has passed quality and preflight and entered scale phase, same workload/retention/gates, includes fenced gateway and fixed query plan. No third-run end-to-end result yet.

## Incremental sealing measured and follow-up

89ea47fa [46643246952](https://github.com/111ignore6/marketworld/actions/runs/46643246952), Linux/Windows both 367 passed/15 skips/1 warning. 100k actions/50k fills, same source, 50% initial to 90% sealed; single sample each. Original extension (delayed delete) vs direct rebuild:

| OS / format | Extend s | Rebuild s | Before bytes | Extended bytes | Rebuilt bytes |
|---|---:|---:|---:|---:|---:|
| Linux V9 | 3.243008 | 3.819325 | 23371776 | 28545024 | 15519744 |
| Linux V10 | 12.770250 | 13.333647 | 22495232 | 27033600 | 13942784 |
| Windows V9 | 3.725934 | 4.552209 | 23367680 | 28536832 | 15515648 |
| Windows V10 | 15.439872 | 16.927348 | 22491136 | 27033600 | 13942784 |

Each extension leaves 13021184 B reusable free pages; file grows despite more compression, since all new blocks/locators inserted before old hot data deletion. V10 measurements precede join-plan fix. 3ea7f77c/904680f4 add exact per-block reclaim in one transaction (default reuse_pages=True, false delayed comparison), same range PK-order keys for both paths, same original prefix/hash/metadata/full verification, new rollback/equivalence tests. Benchmark now starts with identical copies of 50%-sealed candidate and compares delayed vs per-block vs fresh rebuild. [46703789613](https://github.com/111ignore6/marketworld/actions/runs/46703789613) queued at handoff; no new physical savings claim.

## Third completed million-action certification — fixed scale regression

Pinned 16c3c1e4, [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748), job 142843275091, Ubuntu, same 1m durable actions/500k fills/1,000,007 events, four instruments, short IDs, Zstd/Python kernel, direct builds. 372 passed/15 skips/1 warning, all nine stages and all original typed table/state correctness checks succeeded. This includes fixed CROSS JOIN locator plan, fenced gateway append and journal/restore improvements. State fingerprint c52f63d73a1ea654c6a3058166a3dd1f4a8aaffed7451a8f2a2b9ec6fe58fb3a (same as second run).

| Stage | Bytes | Worker seconds | Peak RSS bytes |
|---|---:|---:|---:|
| Generate V8 | 331878400 | 248.988277 | 266498048 |
| Archive + verification | 71283415 | 72.274760 | 314494976 |
| Restore + verification | 331878400 | 56.385495 | 274186240 |
| V9 direct build | 156344320 | 28.687406 | 53428224 |
| V10 direct build | 139292672 | 33.308426 | 58609664 |
| V8 recovery | — | 31.979650 | 275988480 |
| Restored V8 recovery | — | 31.603683 | 273068032 |
| V9 direct recovery | — | 47.431206 | 251285504 |
| V10 direct recovery | — | 47.102248 | 240398336 |

Gateway loop 233.079249s /4290.386235 actions/s; checkpoint 5.442235s. Total sampled lab peak 1030760518 B, max stage RSS 314494976 B. Retained five representation files sum to 1030677207 B; this is an explicitly retained comparison lab, not one production run's storage. Core cold/hybrid capacity and V9 <=60s gate pass; cold <=70 MB stretch, durable >=5000/s, V10 <=30s and lab <=1GB still miss. V10 second-run regression (1041.28s build /1233.61s recover) no longer present. First-to-third and second-to-third are same-workload different CI runs, not isolated attribution of all speedup. Archive restore 56.385s (decode/insert17.001s; recovery28.237s including hash10.315s; pre/post evidence5.527/5.619s). No Windows million certification yet.

## Per-block reclamation comparison completed

904680f4 [46703789613](https://github.com/111ignore6/marketworld/actions/runs/46703789613), jobs 142844227317/142844228087, both 378 passed/15 optional skips/1 warning. Same 100k action source, identical 50%-sealed copies, extension to 90%, all recovered fingerprints equal. Single sample, delayed reclaim first, block reclaim second, direct rebuild third.

| OS / format | Delayed bytes | Block reclaim bytes | Reusable free bytes after block reclaim | Delayed s | Block s | Rebuild s |
|---|---:|---:|---:|---:|---:|---:|
| Linux V9 | 28545024 | 23502848 | 7987200 | 3.270669 | 3.114039 | 3.866728 |
| Linux V10 | 27000832 | 22618112 | 8646656 | 3.589694 | 3.676496 | 4.077710 |
| Windows V9 | 28549120 | 23498752 | 7979008 | 4.712283 | 4.756273 | 5.793324 |
| Windows V10 | 26996736 | 22614016 | 8646656 | 5.438072 | 5.700401 | 6.615194 |

Retained file ~17.7% (V9) /16.2% (V10) smaller than delayed-delete extension; free pages available for later append, physical length not reduced below initial file. Block-local reclaim not universally faster than delayed. V10 100k extension now ~3.68/5.70s; older 12.77/15.44s runs predate SQL fix and are not controlled comparison. No VACUUM; no temporary disk peak measurement in this test.

## Independent hybrid writer milestone

ce94fec7 / 979bd705 / 7548a1ef introduce standalone operator-managed V9/V10 append, checkpoint, private fill polling, exact cross-tier idempotency, standalone hot seal and restart without V8 source, with full semantic recovery before mutation and pre/post full hash chain/locator checks inside sealing transaction. Default quality [46721155020](https://github.com/111ignore6/marketworld/actions/runs/46721155020) passed 375 tests/21 optional skips/1 warning, including injected exception after first hot block deleted. Single-run cooperative lock, DELETE journal/FULL sync, not normal V8 WAL/NORMAL. 049061f7 adds independent writer-cycle benchmark and smoke, [46721434711](https://github.com/111ignore6/marketworld/actions/runs/46721434711) pending at handoff. Same initial snapshot; V8/V9/V10 matched journal/sync; 4k initial actions plus 3 x4k independent actions per representation, restart and standalone seal each cycle, full fingerprint equality. Do not claim writer scale/throughput or power-loss certification before actual results.

## Independent writer cycles completed

049061f7 [46721434711](https://github.com/111ignore6/marketworld/actions/runs/46721434711) jobs 142907616618 (Linux), 142907615705 (Windows), both 382 passed/15 optional skips/1 warning. One sealed seed (4000 actions), three independent 4000-action cycles per representation, all states/final heads identical, checkpoint, close/reopen and standalone seal each cycle. Same DELETE journal/FULL sync for V8/V9/V10; not the V8 production WAL/NORMAL baseline. Fixed execution order, one sample per cycle.

| OS / representation | Cycle 1 actions/s | Cycle 2 actions/s | Cycle 3 actions/s | Final retained B |
|---|---:|---:|---:|---:|
| Linux V8 | 903.123 | 929.343 | 946.475 | 4575232 |
| Linux V9 | 732.871 | 731.206 | 767.030 | 2781184 |
| Linux V10 | 701.387 | 733.616 | 733.782 | 2744320 |
| Windows V8 | 406.126 | 435.578 | 433.447 | 4575232 |
| Windows V9 | 378.037 | 374.678 | 378.257 | 2781184 |
| Windows V10 | 372.943 | 367.288 | 372.424 | 2744320 |

V10 final file ~40.02% smaller than V8, V9 ~39.21%; no sidecar/peak measurement. Per-action FULL/DELETE throughput remains low; no independent writer million-scale or physical power-loss certificate.

## Explicit group commit candidate

72f7eb6f / f4c1c6ac / a1876afb add bounded (1..256) explicit sequential action groups, one outer SQLite transaction, no receipt returned before successful commit. Same FULL/DELETE mode, original per-action hash/identity/receipt logic; no simulated fsync, schema change or weaker sync. Reject conflicting identity/auth and unexpected errors atomically; ordinary rejected orders retain ordinary evidence. Invalidate in-memory handle after failed or uncertain transaction; close/recover before retry. Includes process exit before and after commit, tests for exact sealed/hot retries and rollback; stale lock manually removed only after known child exit. Initial CI type/lint failures fixed. [46728749222](https://github.com/111ignore6/marketworld/actions/runs/46728749222) compares 1/8/32/128/256 commands on same initial V10, 4000 actions/sample, 3 alternating size-order repetitions, exact recovered state and head, group acknowledgement p50/p95 and throughput. Quality and scale comparison pending as of initial write. This is an explicit operator batch API, not transparent independent HTTP request scheduling, per-command latency or power-loss certification.


### Group commit measured results

a1876afb [46728749222](https://github.com/111ignore6/marketworld/actions/runs/46728749222) jobs142933936076 Linux /142933935316 Windows, both 389 passed/15 skips/1 warning; default quality 46728749275 383 passed/21 skips/1 warning. Includes actual subprocess abrupt exit before commit and after commit, recovery and idempotent retry. All samples same recovered state/head; 4000 actions per sample, three alternating repetitions. FULL/DELETE unchanged.

| Group size | Linux actions/s | Linux median p95 group ack ms | Windows actions/s | Windows median p95 group ack ms |
|---:|---:|---:|---:|---:|
| 1 | 986.968 | 1.263 | 944.478 | 1.251 |
| 8 | 2869.210 | 3.159 | 3712.211 | 2.431 |
| 32 | 4205.016 | 8.020 | 6538.997 | 5.960 |
| 128 | 5121.807 | 25.992 | 8773.130 | 15.593 |
| 256 | 5391.070 | 48.785 | 9131.088 | 32.048 |

Size 256 vs size 1 ~5.46x Linux/~9.67x Windows. Size 128 retains ~95%/~96% of maximum tested throughput with smaller group acknowledgement delay. Median of per-sample p95, not independent request latency or queue waiting. Size 32 also useful for a low group-latency budget. No automatic size selection yet; actual workload/arrival rate and fill count matter. This is 4k-action local operator group throughput, not million-scale, HTTP, or power-loss certification. Original evidence, receipt, and synchronous setting preserved. Next benchmark sustained multi-cycle groups, then adaptive bounded group scheduling only with explicit fairness/order/ack guarantees.


## Block size and codec policy: dual-platform 100k

b20ddc95 [46736256098](https://github.com/111ignore6/marketworld/actions/runs/46736256098), jobs142960826005 Linux and142960825420 Windows, both397 passed/18 skips/1 warning. Same source within each OS, 90% prefix, V10, one build per policy, two rotated full recovery/random point query repeats, exact typed evidence and state. Query-only admitted catalog, uniform random 512 sequence samples plus 32 misses; admission excluded from query timing.

| OS / policy | File B | Build s | Median full recovery s | Median point query total s |
|---|---:|---:|---:|---:|
| Linux Zstd256 | 14503936 | 5.262634 | 8.988631 | 1.278103 |
| Linux Zstd1024 | 13942784 | 5.021311 | 8.820091 | 4.734588 |
| Linux Zstd4096 | 13504512 | 4.997080 | 8.789822 | 19.431146 |
| Linux LZ4-1024 | 15798272 | 5.560201 | 9.025898 | 4.752959 |
| Linux auto1024 | 13942784 | 5.354249 | 8.817649 | 4.738505 |
| Windows Zstd256 | 14503936 | 5.287817 | 7.667132 | 1.245870 |
| Windows Zstd1024 | 13938688 | 5.215078 | 7.378626 | 4.931809 |
| Windows Zstd4096 | 13504512 | 5.253377 | 7.267063 | 21.613383 |
| Windows LZ4-1024 | 15798272 | 5.094831 | 8.911054 | 5.212251 |
| Windows auto1024 | 13938688 | 5.597573 | 7.852776 | 5.111237 |

256 rows ~4% larger than 1024, point totals ~3.70x/3.96x faster. 4096 rows ~3.1% smaller, ~4.10x/4.38x slower point totals. Default 1024 remains; no universal optimum. Auto selected Zstd for all 88 blocks on each OS, same payload and file length as fixed Zstd1024; no benefit on this synthetic matched workload. No default codec change.

## Locality-aware batched identity queries

162bb1f6 / 8eb3d40d / 04807ed0: `EvidenceReader.actions(keys)` only admitted query-only snapshot, <=512 keys and <=16 MiB distinct result row wire bytes, <=4096 UTF-8 bytes per key component; distinct keys sorted by sealed locator sequence hint, each still uses original exact action lookup including collision bucket and hot duplicates. Restore requested order and duplicates, missing keys return None. No persisted index/schema/cache increase, no automatic scheduling of independent requests. Tests forced collisions, corrupt locator, bounds, duplicates. Initial import ordering and mypy private re-export errors fixed. [46737956921](https://github.com/111ignore6/marketworld/actions/runs/46737956921) both 400 passed/18 skips/1 warning. Same V10 100k action source, 544 random identities/misses, 3 alternating samples, same cache/admission, exact raw row results.

| OS | Scalar median s | Batch median s | Speedup | Decode calls scalar / batch |
|---|---:|---:|---:|---:|
| Linux | 3.695433 | .978639 | 3.776x | 456 /109 |
| Windows | 5.996778 | 1.617877 | 3.707x | 456 /109 |

76.1% fewer decode calls; not individual request latency, not recovery throughput, no RSS measurement. Batch sorting makes no correctness shortcut and is limited to explicit read-only query batches.

## Python fallback integer bit kernel

ea881ca7 replaces byte-by-byte shifting with bounded 32-value chunks and int.to_bytes/from_bytes. Byte-aligned full chunks, zero padding for final partial chunk; identical existing wire format, native path unchanged. Test all widths0..65 and lengths0,1,7,8,31,32,33,63,64,65,129; reject truncated and nonzero padding. [46738309122](https://github.com/111ignore6/marketworld/actions/runs/46738309122) both401 passed/18 skips/1 warning. 16384 values/sample, seven alternating samples, native disabled, exact bytes/values:

| Width | Linux pack speedup | Linux unpack speedup | Windows pack speedup | Windows unpack speedup |
|---:|---:|---:|---:|---:|
| 1 | .804 | 1.155 | .999 | 1.296 |
| 2 | .719 | 1.200 | .952 | 1.178 |
| 4 | .930 | 1.246 | 1.074 | 1.296 |
| 8 | 1.247 | 1.625 | 1.373 | 1.644 |
| 16 | 1.993 | 2.691 | 2.141 | 2.786 |
| 32 | 3.458 | 4.538 | 3.654 | 4.217 |
| 64 | 6.552 | 7.879 | 6.294 | 7.442 |
| 65 | 6.989 | 8.167 | 6.822 | 8.054 |

These are initial chunk-only microbenchmarks, not full decode speed. c1b80cf4 dispatches scalar packing below 8 bits based on measured regression, direct bytes/list at exactly 8 bits, chunks for wider packing and remaining nonzero widths on decode. d0ed451d/9aa0fdd0 add paired full 100k V10 construction/recovery comparison with identical source/codec/bitstream and explicitly disabled native kernels; [46738802789](https://github.com/111ignore6/marketworld/actions/runs/46738802789) pending at handoff. Default production V8 unchanged; no new format or mandatory dependency.


## Python column selection follow-up (2026-12-02)

Prior bit-dispatch comparison [46738802789](https://github.com/111ignore6/marketworld/actions/runs/46738802789), both jobs completed successfully. Same-source 100k actions, two repeats per arm, Python-only V10 direct build and recovery, exact state and retained 13,938,688 B for every sample:

| OS | Legacy build s | Dispatch build s | Legacy recover s | Dispatch recover s |
|---|---:|---:|---:|---:|
| Linux | 5.051391 | 5.108130 | 9.125149 | 8.941175 |
| Windows | 3.443288 | 3.470629 | 4.570107 | 4.576702 |

No material full-path benefit established; wide bit-width micro gains do not imply whole-engine acceleration.

New candidate 0ea35ac: homogeneous exact int columns calculate plain/dictionary/FOR/delta candidate byte sizes analytically, preserve old tie order and signed i64 validation, allocate only winning offsets/deltas/dictionary mapping and scalar bytes. Mixed/text/blob and Rust paths unchanged. No on-disk version change. 38d6ea8 independent old integer-selection oracle and profiler; 260fd67 tests all four tags, signed limits, exact bytes and decode equality. 6e8ae39 extends full V10 paired comparison with --mode column; 1a1015b adds cross-platform CI steps. The initial local Python 3.13 prototype and its limitations were recorded before the repository was available in this runtime; follow-up checkout, CI and Windows/Python 3.12 measurements are recorded below.

Reproduce:
```sh
python -m marketworld.benchmarks.column_selection_compare
python -m marketworld.benchmarks.codec_fallback_compare --mode column --workdir runtime/column-selection
```

## Local Windows integer-column and resource follow-up (2026-12-02)

On the i5-13500H / Python 3.12.0 target machine, the separate 4096-value integer-column benchmark reported exact v1 bytes and 3.46x–7.87x lower peak traced Python allocations across six integer distributions (input vectors excluded). Encoding time improved 1.04x–1.64x by distribution. Tracemalloc does not measure native allocations or process RSS.

The matched 100k V10 comparison showed no material end-to-end speed change. Build improved 0.67% and full recovery was 0.61% slower locally; file size remained 13,934,592 B and recovered state matched. Linux/Windows CI at `1a1015b` also preserved exact state and file length; build differences were below 1%, recovery differed by at most 1.87%. The paired run used two alternating samples per arm, 90% sealed prefix, 1024-row Zstandard blocks, and disabled native kernels. This supports the candidate as a transient-allocation reduction, not a storage-engine throughput claim.

The local 100k command sampled 90,525,696 B process working set and 88,403,968 B peak workspace file length, with approximately 53.7 CPU seconds. Workspace sampling ran every 100 ms and included the source and four retained candidate files; it is not single-run retained storage, physical allocated disk, or per-stage RSS. See the [local handoff report](iteration-local-storage-validation-2026-12-02.md) for environment, exact samples and the current full test results.

## Externally anchored incremental evidence — local Windows growth run

`incremental_evidence_compare --growing-source` generated one matched V8 source of 100,000 durable actions (50,000 pairs), then alternated full and externally anchored V10 sync/seal arms over 16 growth rounds. Both candidates began at the same 25,002-sequence sealed prefix; each round appended about 3,126 source rows. Zstandard block size was 1,024 rows. On the i5-13500H / Python 3.12.0 host, 16 full sync+seal rounds took 45.135 s wall / 44.344 s CPU. Anchored rounds took 6.782 / 6.469 s (6.66x by wall time). Initial full audit/anchor creation took 3.072 / 3.063 s, and final full audit took 8.054 / 8.000 s. Including both audits, the anchored sequence took 17.908 s wall / 17.531 s CPU, 2.52x lower wall time than the full-path rounds.

Both candidates recovered the same exact state; the final anchored full audit accepted its evidence against the V8 source. The full-path DB was 12,562,432 B and anchored DB 12,660,736 B, a 98,304 B (0.78%) difference caused by different SQLite page-reuse histories; equal DB lengths were not observed. Source generation was shared and took 20.962 s, excluded from both arm totals. A 200 ms process-tree/resource sample recorded peak working set 121,819,136 B, cumulative CPU 95.438 s and peak workspace file length 63,582,400 B. Sampled peaks are lower bounds, not allocated disk or isolated-stage RSS. Machine-readable results are in `runtime/anchored-growth-100k/`; full protocol, limits and verification are in [the iteration report](iteration-incremental-evidence-2026-12-02.md).

See [Storage Next locator range and historical authentication results](iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.


## Verified-header MMR projection (2026-12-02)

Follow-up to the local agent's a25a256 storage-depth checkpoint. Complete audit previously decoded every sealed payload again when constructing the MMR, after exact source comparison and semantic recovery in the pinned candidate transaction. Standalone seal similarly projected full historical BLOBs after full chain verification. 9cf2129 / 33422fc share a private header-only frontier scan in that same verified transaction. All directory coverage, predecessor/head checks, old sealed-prefix commitment, HMAC, exact evidence checks and existing recovery remain. No wire-format, authority, index or durability change; the helper itself is **not** a payload verifier and cannot be used instead of the complete audit. Still O(number of blocks), not an incremental independent-writer certificate.

An isolated SQLite 3.46.1 probe in this execution environment (not a project checkout) used 1000 synthetic blocks, 65,536,000 bytes of artificial BLOB payloads, 66,129,920-byte database, one read transaction, nine alternating warm-up-following samples. Reconstructed identical MMR frontier with the existing leaf/node domains. Full-row projection median 17.138 ms; header projection 9.900 ms (1.73x scan-only). Not real event data, physical disk I/O, RSS or whole audit throughput.

b60fbeb adds real paired V8/V10 benchmark (scan-only old full-row vs header; full audit old repeated payload decode vs projected header, byte-identical tokens); 222121e adds V9/V10 exact frontier, old commitment rejection, active transaction and payload corruption tests; afe3210 includes them in dual-platform anchored-evidence CI, retaining JSON artifact. Full latest CI and real 16k action audit measurements not yet verified. Local checkout blocked by GitHub DNS. Reproduce on a new directory:

```powershell
python -m marketworld.benchmarks.anchor_frontier_compare --workdir runtime/frontier-local --pairs 8000 --repeats 3
```

Next: inspect real audit profile and independent-writer multi-cycle/million results. Do not enable optional locator covering index by default (235k history fixed-delta test showed only ~1.9% round-time improvement for ~28% larger candidate file). Continue compact locator and independent seal verification research with explicit trust/space/correctness gates.


## Recovery projection and validated complete-block join (2026-12-02)

b0b2a27 eliminates the intermediate 12-field dict for every hybrid trade projected during hash-chain verification, semantic replay and checkpoint journal reconstruction. The new helper unpacks the frozen TRADES wire layout and emits the same ordered 9-field mapping, with no casts or normalization changes; malformed row lengths still fail. V8 remains unchanged. 300396e passes already-decoded whole blocks directly into the event/fill join when their range is fully covered. decode_range still validates digest, bounded payload, exact timeline coverage and trade range/index; partial boundary blocks still use filters and the join/chain checks remain unchanged. No new format, index, persistence or trust assumptions.

Isolated Python 3.13.5 experiments in the development container, not a checkout or whole-engine benchmark: 100k synthetic 12-field trade tuples, nine alternating samples, exact reference mapping for every input, median 80.814 -> 21.605 ms (3.74x). Separately, 100k synthetic event rows/50k fills in 100 already-decoded blocks, nine alternating scans, exact result on full and partial ranges, median 21.667 -> 15.264 ms (1.42x). Neither experiment includes real decoding, SQL, hash serialization or journal reconstruction. No claim of overall throughput improvement, memory peak reduction or changed asymptotic complexity.

e9004f1 adds exact typed field/order/arity and real V9/V10 range comparisons with V8 source; 4f94acc adds paired full checkpoint recovery using the same V10 file with a checkpoint and identical projection counts/state; only the trade projection differs between arms, both retain complete verification and the new range path. d6445f8 adds Windows/Linux specialty tests and JSON report artifact. Latest CI, including the prior transaction-fusion candidate, is not confirmed. Fresh GitHub git ls-remote failed DNS in this container, so full project tests could not be executed locally.

Reproduce in a fresh directory:

```powershell
python -m marketworld.benchmarks.recovery_projection_compare --workdir runtime/recovery-projection-local --pairs 8000 --repeats 3
```

Next: confirm all pending CI, profile prefix lifecycle validation and journal restoration at increasing history lengths; study authenticated checkpoint commitments and session-bounded reuse only with explicit trust and fallback. Do not omit complete historical verification or economic checks merely to reduce scan count.


## V10 single-engine HTTP acceptance and equal-durability baseline (2026-12-02)

Confirmed workflow [46912203480](https://github.com/111ignore6/marketworld/actions/runs/46912203480), tested commit `e5d4083`. Linux job 143570394247 and Windows job 143570393705 both succeeded, each with 25 tests passed (one warning), covering API, V10 operator/init, trade/receipt isolation, online seal, restart and fault paths. Both same-source comparison reports have exact_semantic_state_match=true. No new large-scale or native certification implied.

Each arm processes 500 matched pairs (1,000 sequential actions) per sample, three alternating samples. In-process TestClient, no network transport, no HTTP group coalescing, small initial sealed prefix. Both use DELETE/FULL durability; final verification outside timing. The median of the three per-sample throughput and latency statistics is:

| Runner | Engine | actions/s | p50 ms | p95 ms | startup ms | final bytes |
|---|---|---:|---:|---:|---:|---:|
| Linux | V8 reference | 265.359 | 3.674 | 4.341 | 12.007 | 311296 |
| Linux | V10 | 243.056 | 3.990 | 4.746 | 11.543 | 323584 |
| Windows | V8 reference | 208.451 | 4.706 | 5.325 | 10.417 | 311296 |
| Windows | V10 | 188.214 | 5.177 | 5.968 | 12.679 | 323584 |

V10 throughput is 8.40% lower on Linux and 9.71% lower on Windows. For this intentionally small workload (only genesis sealed, trading tail hot), the hybrid metadata overhead is 12,288 bytes; do not extrapolate these file sizes to the million-action sealed-history test. Next profile request admission, auth and transaction boundaries; consider bounded group commit only after preserving participant isolation and deterministic execution.

CI access recovery: commit `e5d4083` publishes trusted push run pointers as commit statuses; the mechanism was confirmed by reading both current workflow results and full failed-job logs. Quality run [46912203567](https://github.com/111ignore6/marketworld/actions/runs/46912203567) stopped on six Ruff diagnostics; `8618861` fixed them. Both runners in [46913112522](https://github.com/111ignore6/marketworld/actions/runs/46913112522) passed Ruff and exposed eight Mypy diagnostics; `4e70cd8` addresses those diagnostics. Full suite on that fix still pending at documentation time. No checks disabled or failure ignored.


## V10 concurrent HTTP admission (2026-12-02)

Confirmed dual-platform workflow [46914970454](https://github.com/111ignore6/marketworld/actions/runs/46914970454), commit `95be7f0`. Ubuntu job 143580330464 and Windows job 143580330020 both succeeded; 28 tests passed on each (one warning), including concurrent retries/conflicts, queue capacity/drain and injected precommit rollback. Both same-source admission reports have exact_final_semantic_state=true.

Each sample uses 8 concurrent TestClient threads, 500 noncrossing buy/cancel pairs (1,000 actions), same V10 genesis, FULL/DELETE, three alternating repeats. Single arm uses maximum group 1 and zero collection wait; grouped arm maximum 32 and 1 ms wait. Both share queue, authentication and worker. Median of three per-sample metrics:

| Runner | Arm | actions/s | p50 ms | p95 ms | transactions per 1000 requests | mean group |
|---|---|---:|---:|---:|---:|---:|
| Linux | single | 246.963 | 31.939 | 33.507 | 1000 | 1.000 |
| Linux | grouped | 317.163 | 25.121 | 27.601 | 368 | 2.717 |
| Windows | single | 267.500 | 29.384 | 33.637 | 1000 | 1.000 |
| Windows | grouped | 269.195 | 31.292 | 35.685 | 129 | 7.752 |

Linux throughput +28.43%, P95 -17.63%, transactions -63.2%. Windows throughput +0.63%, P95 +6.09%, transactions -87.1%; no material throughput improvement established. Maximum observed group 7 (Linux) and 8 (Windows). The timing difference may involve collection wait, platform scheduling or HTTP overhead; not profiled yet. Do not extrapolate to matching-heavy, long-history, actual network or deterministic multi-agent fairness. Concurrent arrival order differs, but exact final semantic state and independent replay match. Next compare zero-wait greedy grouping versus timed collection, measure low-load delay and authentication/transaction costs, then choose one sensible default rather than add user-facing mode proliferation.

Quality at `4e70cd8` [46913372115](https://github.com/111ignore6/marketworld/actions/runs/46913372115) confirmed dual-platform 497 passed, 26 skipped, one warning. The concurrent admission change had one Ruff unused import; `c2fe2ae` fixed it. Its [quality run 46915077424](https://github.com/111ignore6/marketworld/actions/runs/46915077424) confirms Linux Ruff, Mypy (117 source files) and 500 passed, 26 skipped, one warning in 29.06 s. Windows Ruff and Mypy passed, full Pytest pending at the time of this entry. No checks disabled.


## Transaction-local authentication and zero-wait admission selection (2026-12-02)

Confirmed [46916745841](https://github.com/111ignore6/marketworld/actions/runs/46916745841) at `4915344`: both hosted Linux/Windows HTTP specialty jobs succeeded (28 passed, one warning each). The serial matched-pair V8/V10 same-source equal DELETE/FULL comparison reported exact semantic state match and median throughput:

| Runner | V8 actions/s | V10 actions/s | V10 relative throughput |
|---|---:|---:|---:|
| Linux | 325.125 | 304.468 | 93.65% |
| Windows | 180.581 | 173.430 | 96.04% |

The deficit is now 6.35% / 3.96% in this run, rather than the 8.40% / 9.71% in the earlier run. Hosted runner differences prevent attributing this cross-run change solely to authentication. Within each run the two engines used matched durability and alternating repeats.

Three-arm V10 comparison: same genesis and code including transaction-local authentication, three rotated repetitions, noncrossing buy/cancel pairs. Eight-client case 500 pairs per arm; single-client case 150 pairs. Single=group 1/no wait, greedy=group 32/no wait, timed=group 32/1 ms. Median actions/s:

| Runner / clients | Single | Greedy | Timed |
|---|---:|---:|---:|
| Linux / 8 | 264.450 | 344.498 | 356.284 |
| Windows / 8 | 190.376 | 240.127 | 213.310 |
| Linux / 1 | 301.692 | 300.126 | 230.712 |
| Windows / 1 | 176.751 | 176.449 | 52.297 |

All four reports have exact_final_semantic_state=true. Greedy gives +30.27% Linux and +26.13% Windows at eight clients; at one client -0.52%/-0.17%. Timed grouping loses 23.53%/70.41% at one client. OS timer/scheduling effects are plausible but not independently profiled. Set greedy (32 max, zero artificial wait) as sole normal default in `8572740`; retain timed/single settings internally for benchmark comparisons. No new on-disk format or operator-visible mode proliferation. In-process HTTP excludes real network transport; this is not deterministic fairness or a million-action run.

Quality run [46915077424](https://github.com/111ignore6/marketworld/actions/runs/46915077424) is fully green on both platforms (500 passed, 26 skipped, one warning, 117 source files). New code exposed one Ruff long-line and one Mypy cancel credential union issue; corrected in `ef900b1` and `a1f26c8`. Latest default-change full quality remains pending at this documentation point. Next prioritize complete experiment orchestration and deterministic action windows, then re-measure V10 sustained storage/recovery at realistic history lengths rather than indefinitely tune tiny HTTP workloads.


## V10 request-pipeline instrumentation and WAL/FULL lab (2026-12-02)

Previous zero-wait production policy quality run [46917284046](https://github.com/111ignore6/marketworld/actions/runs/46917284046) is confirmed green on both platforms. Commit `33e39ae` introduces async receipt waiting via the existing writer Future; queued actions are marked running before admission, so cancellation of an HTTP waiter does not cancel an accepted action or invalidate the worker. No change to storage format, scope checks, idempotency, FIFO or commit-before-receipt. The only normal wait path is asynchronous; a thread-wait parameter exists solely to measure the same admission/worker code. The writer remains single-threaded.

Linux specialty job 143595520533 in [46919177238](https://github.com/111ignore6/marketworld/actions/runs/46919177238), commit `556c067`, passed 30 tests and the pipeline experiment. Eight concurrent in-process clients, 300 noncrossing submit/cancel pairs (600 actions), three rotated repeats, same genesis, max group 32, zero wait, FULL sync. Medians of the three sample metrics:

| Arm | actions/s | P50 ms | P95 ms | writer execution s | sampled peak database family bytes |
|---|---:|---:|---:|---:|---:|
| thread wait / DELETE | 558.674 | 13.270 | 23.471 | 1.0616 | 270928 |
| async wait / DELETE | 562.597 | 12.619 | 25.062 | 1.0101 | 270936 |
| async wait / WAL | 655.074 | 10.981 | 24.268 | 0.8611 | 3967040 |

Async versus thread wait +0.70%; WAL versus async DELETE +16.44% with about 14.64x sampled peak database-family bytes. Final file about 233 KB and exact final semantic state in all arms. WAL is private-copy only, auto-checkpoint 1000 pages and explicit TRUNCATE/checkpoint plus return to DELETE before release; peak sampled every 10 ms can miss transient spikes. No abrupt crash or power-loss certification; default journal remains DELETE/FULL.

Writer phase median aggregate wall time for async DELETE: lock 0.054 ms, begin/fence 170.625 ms, action execution (including storage queries and inserts) 547.986 ms, commit/cleanup 263.015 ms, auth 1.779 ms (subset of action execution). Median writer execution 1.0101 s vs median whole workload 1.0665 s (~94.7% ratio of medians, not a causal decomposition). WAL commit/cleanup median 125.899 ms. Phase medians need not sum exactly; queue wait sums overlap across requests. Results do not isolate Python CPU from SQL inside actions, or represent production transport latency. The main opportunity in this workload is writer-side action/transaction costs, not simply changing wire protocols. Windows pipeline results pending at entry time.

A separate typed-codec lab added in `edfc330` compares JSON+Pydantic, Pydantic direct JSON, msgspec JSON and msgspec MessagePack on 30k valid order records with exact normalized field equality. msgspec installed only in the specialty job; no production dependency. Coercion/error semantics and real HTTP overhead are explicitly excluded. The six B023 loop-closure Ruff diagnostics in the benchmark monitor were fixed by binding the monitor inputs in the same commit. New Linux quality success observed on `edfc330`; final Windows quality and codec results still pending. Do not add transport stacks based on isolated decode speed alone.


## Exact identity probe reuse and new technology screening (2026-12-02)

Baseline quality [46919749162](https://github.com/111ignore6/marketworld/actions/runs/46919749162) at `8b738c7` is fully green: 502 passed, 26 skipped, one warning, 118 checked source files on both platforms. HTTP/codec specialty [46919749240](https://github.com/111ignore6/marketworld/actions/runs/46919749240) succeeded on both, 30 tests per platform. Typed decoding 30k valid orders, median decodes/s:

| Platform | JSON + Pydantic | Pydantic JSON | msgspec JSON | msgspec MessagePack |
|---|---:|---:|---:|---:|
| Linux | 238588 | 668913 | 4140715 | 5028813 |
| Windows | 189843 | 538261 | 2810239 | 3278975 |

JSON bytes 3547780, MessagePack 2821706 (-20.46%), exact normalized fields. Valid input microbenchmark only, no equivalent malformed input/coercion semantics, no production msgspec dependency. Pipeline repeat medians thread/async DELETE/async WAL actions/s Linux 214.421/183.360/261.714, Windows 288.137/298.468/333.500. WAL versus async DELETE +42.73%/+11.74%; sampled peak bytes 270928 -> 3991760 / 258624 -> 4004120. Hosted runner variability is substantial; async waiting is not a proven consistent throughput gain. Keep production DELETE/FULL, not an automatic WAL switch.

`1903b55` reuses the exact absence lookup only inside the current active healthy write group, bound to run, participant, action and expected head. Consumed once; invalidated at cache/transaction boundaries. Without proof, the writer still checks both sealed and hot identity, and the base head/anchor check and UNIQUE constraint remain. Positive receipt lookup reuses the original row and reader, checks predecessor and reads original fills; no altered receipt fields. Multi-fill insertion uses executemany. `b145cf8` adds boundary, cross-tier retry and wrong-key regressions, plus controlled same-code probe comparison. [46921888512](https://github.com/111ignore6/marketworld/actions/runs/46921888512) Linux passed 31 tests and all paired samples: 2,000 matched pairs, 32-action FULL/DELETE groups, 3 alternating repeats. Control discards proof; both arms share other optimizations. Lookup 4000 + persistence probe 4000 -> lookup 4000 + persistence probe 0; median actions/s 3535.221 -> 3886.653 (+9.94%), final database 1183744 bytes in both, exact semantic recovery equality. No HTTP or million-action claim. [46921888460](https://github.com/111ignore6/marketworld/actions/runs/46921888460) Linux quality green: 505 passed, 26 skipped, 1 warning; 119 source files strict Mypy. Latest Windows results pending at entry time.

Isolated development-container SQLite 3.46.1 WAL budget screening (not MarketWorld, filesystem-dependent): 4096 synthetic unique events, 32 per FULL transaction; identity SELECT, event insert, rolling SHA256 head UPDATE, two indexes. Three rotated runs per arm; identical row count and digest, integrity_check, checkpoint on close. WAL variants use journal_size_limit=0 and autocheckpoint 64/256/1000 pages. Median actions/s and sampled database-family peak after commit (not transient peak):

| Mode | actions/s | peak bytes | final bytes |
|---|---:|---:|---:|
| DELETE | 16567.41 | 921600 | 921600 |
| WAL 64 pages | 28522.54 | 1296432 | 921600 |
| WAL 256 pages | 36850.20 | 1996904 | 921600 |
| WAL 1000 pages | 38572.26 | 4951568 | 921600 |

256 pages retained 95.5% of 1000-page throughput and lowered sampled peak by 59.7% in the synthetic lab. This is a screening result only. Next validate bounded WAL with real V10, long readers, abrupt exit and reopening before any production decision. SQLite journal_size_limit controls retained file size on reset, not a hard bound on active WAL. Official references https://sqlite.org/wal.html and https://sqlite.org/pragma.html. Consider SQLite statement counters/scanstatus (https://www.sqlite.org/c3ref/stmt_status.html) and APSW only as profiling lab alternatives; adopt native Rust/C++ batch execution only on measured bottlenecks with exact differential checks. No new engine or format.


## Real V10 bounded WAL and head-query fusion (2026-12-03)

Previous exact-probe run [46921888512](https://github.com/111ignore6/marketworld/actions/runs/46921888512) is now confirmed successful on both platforms (31 tests each, one warning). Windows median 3003.599 -> 3240.873 actions/s (+7.90%), Linux 3535.221 -> 3886.653 (+9.94%). Previous full quality [46921888460](https://github.com/111ignore6/marketworld/actions/runs/46921888460) green on both: 505 passed, 26 skipped, one warning, 119 checked source files.

Commit `a4ab8bd` adds actual V10 same-source grouped WAL comparison and
long-reader/abrupt-exit tests. [46923557025](https://github.com/111ignore6/marketworld/actions/runs/46923557025)
succeeded on both Linux (job 143611747284) and Windows (143611746750), 33
tests passed per platform, one warning. Each sample uses 2,000 matched
pairs, 4,000 actions, 32-action groups, FULL synchronization; three
rotated repetitions on a single copied V10 genesis. WAL uses
journal_size_limit=0, different autocheckpoint page thresholds, and
TRUNCATE/checkpoint plus return to DELETE on clean exit. Medians:

| Mode | Linux actions/s | Windows actions/s | sampled peak family bytes (both) | final bytes (both) |
|---|---:|---:|---:|---:|
| DELETE | 4147.729 | 8071.937 | 1163264 | 1163264 |
| WAL 64 pages | 4771.597 | 9870.701 | 1509232 | 1163264 |
| WAL 256 pages | 5075.230 | 10254.777 | 2210184 | 1163264 |
| WAL 1000 pages | 5155.709 | 10435.203 | 5184992 | 1163264 |

256 pages gives +22.36% Linux / +27.04% Windows versus DELETE,
retains 98.44% / 98.27% of 1000-page throughput, and reduces sampled
peak family space by 57.37% versus 1000 pages. Linux group P95
15.363 -> 8.326 ms; Windows 4.158 -> 3.607 ms. All arms have exact
semantic state equality and identical final bytes. SQLite 3.46.1 Linux,
3.49.1 Windows. Post-commit sampling can miss transient rollback-journal
peaks; these numbers are not hard runtime resource caps. Final checkpoint
excluded from throughput (256-page close median 2.963/2.052 ms).
This is a matched-action group-writer benchmark, not HTTP throughput or
million-action sustained workload. Abrupt exit test uses child os._exit
during an uncommitted group after committed receipts; recovery retains only
committed actions, explicit disposable-file cleanup and idempotent reopen
succeed. Pinned reader test confirms checkpoint starvation despite a
one-page trigger. No power-cut test. Default service remains DELETE/FULL:
256 pages is leading experimental policy, not a deployment decision.
Next test realistic long-history sealing/checkpoints and controlled
reader lifetimes, explicit crashed-session ownership/reopen handling and
disk budget admission; do not automatically delete WAL or writer lock.

Commit `5027443` fuses the declared head and actual append anchor into one
indexed query, still preferring hot tail when present and comparing both
sequence and hash, plus expected head. Reader initialization fuses the
run and prefix metadata queries without changing schema checks. Isolated
in-memory SQLite 3.46.1 container microbenchmark (not the full V10 engine):
40,000 repeated queries per sample, seven alternating samples, synthetic
10,000 hot rows, one fully sealed run, exact tuples for hot/sealed/missing.
Median hot 0.16413 -> 0.14345 s (1.144x), fully sealed 0.22130 -> 0.12687 s
(1.744x). Query plan uses run, timeline and prefix indexes. No aggregate
engine throughput claim for this change. Actual V10 regression tests check
both tail types, stale head, missing run and corrupted declared hash
rollback. Latest head-fusion full quality pending at documentation time.


## Matched V8/V10 engine acceptance gate (2026-12-03)

User direction: V10 must aim to outperform the V8 reference across write throughput,
recovery, historical queries, retained storage, and lifecycle cost, not merely compress
history. Preserve exact receipts, economic state, and FULL durability. V8 remains a
reference/export format only, not another deployed backend. Comparison results
must not be hidden when a dimension fails.

Previous head-fusion quality [46923887919](https://github.com/111ignore6/marketworld/actions/runs/46923887919)
confirmed both platforms green: 509 passed, 26 skipped, one warning,
120 source files checked by Mypy.

`8d168b0` adds engine-gate: V8 reference-only grouped transaction adapter
and actual V10 GroupWriter, matched initial state and deterministic ordered
commands, 32-action groups, FULL on both DELETE and WAL (256-page threshold).
Three successive cycles of 4000 actions / 2000 fills, cumulative 12000 actions
per arm. Both checkpoint each cycle; V10 additionally seals (zstd, hot
preflight and complete post-seal verification). Compare every receipt and
independent recovered state. Measure startup, write, checkpoint, seal,
close, full recovery, first 32 sealed/hot retries, sampled peak database
family and retained bytes. No VACUUM, no network; growing-history cycle
medians are not identical-size repeated samples. Benchmark runs complete
even if performance gates fail, to retain evidence. V8 reference grouping
is not a new production interface.

Baseline [46924872783](https://github.com/111ignore6/marketworld/actions/runs/46924872783)
succeeded on both platforms (one smoke test each). Median write actions/s,
median complete lifecycle seconds, median 32-retry group milliseconds:

| Platform / policy | V8 write/s | V10 write/s | V8 lifecycle s | V10 lifecycle s | V8 retry ms | V10 retry ms |
|---|---:|---:|---:|---:|---:|---:|
| Linux DELETE | 6851.791 | 6137.164 | 0.624 | 1.018 | 0.854 | 192.758 |
| Linux WAL | 9391.778 | 8868.410 | 0.638 | 0.908 | 0.837 | 198.822 |
| Windows DELETE | 3617.766 | 3181.009 | 1.368 | 2.197 | 2.077 | 417.695 |
| Windows WAL | 4890.502 | 4141.886 | 1.084 | 1.910 | 2.026 | 421.802 |

Final retained bytes 3,276,800 -> 2,117,632 (-35.38%) across arms. Final
WAL recovery Linux 0.345 -> 0.491 s, Windows 0.659 -> 1.022 s. Every
receipt and final state matched. For both policies on both OSes, only
the retained-space performance gate passed; write, recovery, lifecycle
gates did not. This exposes an especially severe cold-retry bottleneck.

`bdb8698` combines the exact hot index probe and cold fingerprint probe
into one indexed compound SQL statement for V10; the absent case performs
one statement after reader setup. Positive candidates still decode and
check original identities, reject cross-tier duplicates and enforce the
collision bucket bound. V9 reference path unchanged. `0a0049d` reuses the
same EvidenceReader and bounded exact block decode cache only inside the
pinned active action group; clears it at every nested mutation/transaction
boundary. No persistent reader metadata or proof reused across groups.
Regressions exercise cold/hot identity, exact retries, decode count,
read-after-write and invalidation.

Linux retest [46925279436](https://github.com/111ignore6/marketworld/actions/runs/46925279436)
at `0a0049d` passed all three specialty tests and exact receipt/state
comparison. Median 32-retry latency DELETE V10 38.127 ms, WAL V10 38.071 ms,
versus previous run 192.758/198.822 ms. Hosted runners differ; this is
cross-run evidence, not an isolated causal speedup. Current WAL write
V8 6841.552/s vs V10 5517.910/s, lifecycle 0.771 vs 1.440 s, retry
V8 1.159 vs V10 38.071 ms. Final storage identical to baseline; final
WAL recovery V8 0.442 vs V10 0.691 s. Write, recovery and lifecycle
gates remain failed. Do not claim comprehensive engine superiority.
Next profile decode, range point lookups and block-local fill extraction;
consider native typed verification and exact bounded content-keyed cache
only with adversarial corruption checks. WAL remains lab-only, pending
normal crashed-session ownership and recovery and sustained log-budget
validation. No auto-delete of stale lock or WAL. Windows retest and final
full quality pending at this entry.


## Bounded exact-content receipt cache and ordered fill lookup (2026-12-03)

Prior engine-gate retest [46925279436](https://github.com/111ignore6/marketworld/actions/runs/46925279436)
succeeded on both platforms: Windows median 32-retry group DELETE 65.071 ms,
WAL 57.311 ms, compared with the preceding run 417.695/421.802 ms.
Cross-run hosted runner timing is not a causal speedup. Prior quality
[46925279132](https://github.com/111ignore6/marketworld/actions/runs/46925279132)
fully green, 512 passed, 26 skipped, one warning and 121 source files
checked on each platform.

Commit `34f9bad` adds an owner-local bounded LRU of decoded immutable
sealed blocks used only by the locked receipt action path. Every hit
requires exact equality of the complete freshly read RangeBlock, including
compressed payload, not a claimed digest or sequence alone. Current
locator probes, database snapshot, head/prefix checks and transaction
invalidation remain. No cached negative lookup or persistent authority.
Maximum four entries, 4096 rows and 2 MiB aggregate encoded input
(raw column encoding plus stored payload); not an RSS cap. Binary-search
boundary fill ranges use the ascending trade sequence invariant validated
by decode_range; full interior ranges yield directly. Regression checks
cross-group zero additional decode for a retained working set, mutation
invalidation of the reader, changed compressed bytes despite identical
claimed digest, and cache bounds.

Commit `8a597d6` adds paired same-code receipt-cache benchmark.
[46928723408](https://github.com/111ignore6/marketworld/actions/runs/46928723408)
passed on both platforms (four specialty tests each). Each arm opens
the same sealed 4,000-action database and retries 640 receipts in 20
groups of 32, alternating two clustered windows in different blocks,
three alternating repetitions. Both arms use binary fill seeks.
Control disables only the shared cache; startup and final recovery
excluded. Median results:

| Platform | Group-local receipts/s | Shared receipts/s | Speedup | Decode calls | Cache rows | Cache encoded bytes |
|---|---:|---:|---:|---:|---:|---:|
| Linux | 1126.371 | 3083.993 | 2.738x | 60 -> 3 | 3077 | 449088 |
| Windows | 859.256 | 2283.134 | 2.657x | 60 -> 3 | 3077 | 449198 |

Exact receipts and recovered state in all arms. 95% fewer decodes
for this clustered working set. Not random cold miss performance,
not network throughput and not a new full-recovery result.

The same specialty run also repeated the 12,000-action four-arm
V8/V10 engine gate. Linux DELETE median write 3918.220 vs 4843.472
actions/s (V10 +23.6%); Linux WAL 6668.691 vs 5815.465;
Windows DELETE 4724.831 vs 3576.709; Windows WAL 6416.253 vs 4514.275.
Only the Linux DELETE write gate and all retained storage gates pass;
all recovery and lifecycle gates fail, exact state and receipt
comparison passes. Median WAL 32-retry group after independent reopen:
Linux V8 1.118 ms vs V10 29.650 ms; Windows V8 1.565 vs V10 40.111 ms.
These independent-reopen groups include initial decode, unlike the
warm repeated-window benchmark. Hosted runner variability remains high;
do not declare comprehensive superiority. Next prioritize cold first
access and full audit/recovery, not larger unbounded caches. Compare
smaller independently decodable blocks, native range decoding and
validation, and point receipt projection from already validated blocks.

Quality [46928723434](https://github.com/111ignore6/marketworld/actions/runs/46928723434)
flagged two Mypy errors in the new benchmark (receipt list annotation and
decoder import from a non-exporting module); `1ed026f` fixes both without
changing runtime behavior or weakening checks. Latest quality/specialty
rerun pending at entry time. WAL remains experimental. No format change,
V11, dependency change or main merge.


## Native V10 range certification and block-granularity screening (2026-12-03)

Previous cache fix quality [46928920733](https://github.com/111ignore6/marketworld/actions/runs/46928920733)
and specialty [46928920706](https://github.com/111ignore6/marketworld/actions/runs/46928920706)
are confirmed green on both platforms: 513 passed, 26 skipped, one warning
and 122 checked source files on both quality runners.

The existing Rust/PyO3 0.3.0 kernel already provides complete v1 column
encode/decode (BLOCK_API=2) and packed locator support (LOCATOR_API=1).
Its column decoder spends the same expanded scalar budget as the Python
post-decode check: null 1, integer 9, text 5+4*Unicode scalar count,
blob 5+byte length, and 5 bytes per column. Budget enforcement precedes
row materialization. Commit `3f5bda5` removes only the redundant Python
expanded-budget scan when the exact whole-column ABI is active. Python
and bit-only paths retain the check; range digest, frame validation,
row ordering, predecessor/head, trade index and semantic recovery
checks are unchanged. Native regression compares decoded rows and
recovered state, verifies no duplicate Python budget scan, rejects
altered digest; existing native malformed-column and expanded-budget
tests remain required.

The marker-only native-v10 workflow builds release abi3 wheels on
Linux and Windows with maturin, checks exported APIs and runs native
codec, locator, range, recovery, HTTP and engine-gate tests. New
native_v10_compare compares Python and Rust on precisely the same
sealed V10 files (128/256/1024-row blocks, Zstd, 12,000 matched actions,
6,000 fills, 128 uniformly sampled original action identities,
3 alternating repetitions). It checks exact raw rows and Python
types plus independent recovered state. Reports file length, build
time, full recovery and point evidence time, not HTTP receipts or
cold OS disk access. Production defaults remain unchanged pending
actual results. No new persistent format or runtime dependency.
The local container does not have a working native build/repository
checkout; remote native certification is required.

Technology screening: borrow fine-grained page-index ideas from
Apache Parquet (https://parquet.apache.org/docs/file-format/pageindex/);
evaluate SIMD-BP128/Stream VByte (https://arxiv.org/abs/1709.08990)
against current integer coding only on representative data distributions.
Potential future SHA-256 hardware acceleration and bounded parallel
block verification must preserve canonical digest and ordered reduction,
including exact cross-block identity checks. Maturin abi3 wheel packaging
(https://pyo3.rs/main/building-and-distribution) can avoid a user-side
Rust toolchain if native certification supports promotion. No claim
of SIMD, SHA-NI, parallel verification or new native speedup yet.


Linux native-v10 [46930564195](https://github.com/111ignore6/marketworld/actions/runs/46930564195)
(job 143637711675, commit `3f5bda5`) successfully built and installed the
release wheel, passed 30 native/codec/cache tests and 24 native-configured
recovery/API/engine-gate tests (one warning), and completed all exact
differential samples. Same 3,825,664-byte V8 source, 12,000 actions/6,000
fills, fully sealed V10. Median:

| Rows/block | V10 bytes | Python recovery s | Rust recovery s | Python 128 points s | Rust 128 points s |
|---|---:|---:|---:|---:|---:|
| 128 | 1761280 | 0.533674 | 0.348779 | 0.103901 | 0.017548 |
| 256 | 1540096 | 0.514718 | 0.331995 | 0.190127 | 0.028444 |
| 1024 | 1470464 | 0.508171 | 0.332814 | 0.673999 | 0.090523 |

At 256 rows, Rust recovers 35.5% faster in elapsed time than Python and
point evidence is 6.68x faster than Python on the same file. Compared
with Python 1024, Rust 256 point evidence is 23.70x faster, recovery
34.67% less elapsed time, with 4.74% more retained file bytes. The
comparison changes both kernel and block size; it is not an isolated
single algorithm speedup. 256/Rust is a promising candidate because
128/Rust uses 14.36% more space than 256/Rust and offers lower point
latency but slower full recovery in this sample. No V8 performance
comparison for these timed read/recovery samples and no full production
promotion yet. Windows native build and latest full quality remain
unconfirmed at this entry. The Linux result justifies native-wheel
packaging and a native-configured matched engine gate next.


## Wide-word native integer unpack screening (2026-12-03)

Previous native-v10 [46930564195](https://github.com/111ignore6/marketworld/actions/runs/46930564195)
is confirmed successful on Windows as well as Linux, 30+24 native tests
each. Windows 128-row Python/Rust recovery 1.183217/0.755511 s, 128 random
points 0.246685/0.048878 s; 256-row 1.166599/0.952436 s recovery,
0.450983/0.104428 s points; 1024-row 1.063464/0.685447 s recovery,
1.457187/0.213417 s points. Exact original rows, types and recovered state.
Windows favors 1024 for full recovery in this run, 128 for random access;
256 remains a candidate, not a universal optimum. Both full quality jobs
[46930564157](https://github.com/111ignore6/marketworld/actions/runs/46930564157)
green: 513 passed, 27 skipped, one warning, 123 checked source files.

C++17 local GCC 14.2.0 -O3 screening: native scalar byte accumulator
(two 64-bit limbs for up to 65-bit values) vs bounded machine-word
windows using memcpy and explicit little-endian tails. Same independent
LSB-first bit oracle, 66 widths (0..65) x eight counts
(0,1,2,7,31,32,257,16384), exact values and malformed padding checks.
Seven alternating samples, 128 repetitions of 16,384 values per sample,
preallocated output, no Python or storage. Median ns/value:

| Width | Scalar | Word window | Scalar/window |
|---:|---:|---:|---:|
| 1 | 1.378 | 1.934 | 0.71 |
| 4 | 1.828 | 2.008 | 0.91 |
| 8 | 2.318 | 2.006 | 1.16 |
| 12 | 2.608 | 1.921 | 1.36 |
| 16 | 3.086 | 1.885 | 1.64 |
| 24 | 3.889 | 1.950 | 1.99 |
| 32 | 4.880 | 1.937 | 2.52 |
| 48 | 6.088 | 1.926 | 3.16 |
| 64 | 7.560 | 1.987 | 3.80 |
| 65 | 7.721 | 2.207 | 3.50 |

Reproducible C++ algorithm lab in native/experiments/word_window.cpp.
These are two C++ algorithms, not a C++ versus Rust language benchmark,
not a SIMD claim, and not end-to-end V10 throughput.

Commit `98ae16e` transfers the wide-word approach into the existing
safe Rust decoder: width 0 direct zeros, narrow scalar path, aligned
16/32/64 fixed-stride loads, other >=16 widths bounded word window with
at most one extra byte (width + bit shift <=72). Exact-length and
padding rejection preserved, no unsafe, no ABI or wire-format change.
New independent chunk integer oracle tests all 66 widths and eight
counts, including tails and extra-length rejection. C++ lab is not
a runtime dependency. Rust build/differential certification pending.

`c245e35` adds explicit block-row policy to the existing matched V8/V10
engine gate (same genesis, 12k actions, FULL, 32-action groups, DELETE
and WAL). Native-v10 workflow now also executes Rust V10 at 256 rows
against V8, including sealing, restart, exact receipts, and retained
storage. No production default changed. Quality line-length correction
included in next commit. Native jobs are marker-triggered; actual
results must be checked before claiming an engine speedup.


Linux native-wide [46933012616](https://github.com/111ignore6/marketworld/actions/runs/46933012616)
at `98ae16e` passed 31 native codec/cache/locator tests and 24 native-configured
recovery/API tests, including the 66-width independent oracle. All 128/256/1024
policy raw row/type and recovered state comparisons passed. No isolated
Rust old/new performance arm: C++ timings justify the algorithm candidate
but cannot be used as a measured speedup of Rust or of the engine.

Linux native engine gate [46933041614](https://github.com/111ignore6/marketworld/actions/runs/46933041614)
at `c245e35` succeeded, with 31+24 native tests and all exact receipts/state.
Same 12,000 actions and FULL grouping, V10 native/256 rows:
 
| Policy | V8 write/s | V10 write/s | V8 final recovery s | V10 final recovery s | V8 median lifecycle s | V10 median lifecycle s |
|---|---:|---:|---:|---:|---:|---:|
| DELETE | 5852.392 | 5647.687 | 0.445384 | 0.458388 | 0.899093 | 1.163335 |
| WAL | 7519.407 | 6664.765 | 0.459952 | 0.463412 | 0.702520 | 1.055413 |

Final retained V8 3,276,800 bytes vs V10 2,101,248 (-35.88%).
WAL final recovery gap +0.75%, DELETE +2.92%; write and lifecycle gates
still fail. Median 32-retry WAL 1.174 vs 12.003 ms; not parity.
The near-recovery parity is a same-run comparison, not proof of sustained
or million-action superiority. New native configuration combines
kernel and 256-row policy; does not isolate the new wide unpack path.
Windows native engine-gate and latest full quality still pending at
entry time. A Ruff E501 in the engine gate was corrected in `3be907d`.
Next isolate native wide-unpack speed on actual encoded columns, then
profile exact event hash verification and reduce complete seal/reopen
lifecycle work without removing integrity guarantees. Keep production
default unchanged until dual-platform and larger-scale evidence.


## Infrastructure bottleneck audit and bounded seal cadence (2026-12-03)

Prior native engine gate [46933041614](https://github.com/111ignore6/marketworld/actions/runs/46933041614)
is confirmed successful on both OSes. Windows WAL median V8/V10 write
9092.831/6722.343 actions/s, lifecycle 0.602736/1.012085 s,
final independent recovery 0.399558/0.399465 s. Final retained bytes
3276800/2101248. Final cycle (4000 actions) breakdown, seconds:
V8 startup 0.260910, write 0.438320, checkpoint 0.031850, seal 0,
close 0.003027; V10 startup 0.262374, write 0.605199, checkpoint
0.032373, seal 0.310368, close 0.002145. The roughly 0.478352 s
extra lifecycle is dominated by 0.310368 s seal and 0.166879 s
write differences; recovery now near parity in this sample, not
proof of sustained parity. Prior fixed quality run
[46933099387](https://github.com/111ignore6/marketworld/actions/runs/46933099387)
green on both. No new production native default.

Code inspection: each new action reconstructed EvidenceReader, checking
user_version, locator table layout, and current head/prefix in three
separate Python/SQLite calls. `1ce0a30` fuses these into a single
outer indexed SELECT using SQLite table-valued pragma_user_version
and schema subqueries. It does not reuse stale layout or head state;
the same table count/name and boundary checks remain, including
unexpected duplicate locator tables. One outer VM invocation still
has an internal pragma trace record, not a claim of only one underlying
operation. Local SQLite 3.46.1 isolated in-memory test (synthetic
runs/prefix/fingerprint schema, 50,000 calls x seven alternating samples,
equal header tuples, unexpected table creation and rollback checked):
median 0.355688 -> 0.329446 s (-7.38% elapsed). No engine throughput
claim. New regression exercises both V9 and V10 and rollback.

Structural issue: every seal performs a complete post-seal chain,
locator, range catalog, FK and integrity audit of accumulated history
in addition to hot preflight and exact block roundtrip. With fixed
chunks and K seals, full post-audit work grows as O(K^2) in K.
For six equal 2000-action cycles, eager sealing covers approximately
42000 action-visits in post-audits, versus 18000 if sealing every
three cycles, ignoring genesis/checkpoint rows; hot-preflight work
is unchanged. This is an analytical count, not measured time.
New infrastructure_profile experiment keeps one writer session,
same 32-action groups, WAL/FULL 256 pages, native kernel and 256-row
Zstd blocks. Same checkpoint cadence, eager vs at most three cycles
of unsealed actions, final seal mandatory, all actual seals retain
hot preflight and complete post-audit. Measures lifecycle, write,
checkpoint, total and max seal pause, final recovery, sampled peak
database family and retained bytes; separate cProfile/SQL trace
diagnostic run outside timing samples. No new deployment policy.
The hot bound is a row-count trigger in this synthetic workload,
not a hard disk quota. Exact final economic recovery required.

The initial trace closure Ruff B023 was corrected in `92e3c8c`.
Latest Linux quality [46933776822](https://github.com/111ignore6/marketworld/actions/runs/46933776822)
green: 515 passed, 28 skipped, one warning, 124 checked source files.
Latest Windows quality/native-profile results pending at entry time.

Proposed next architecture: authenticated immutable historical segments
with bounded mutable tail and separate build/commit stages. Candidate
compression/validation may be prepared in bounded memory outside the
writer-critical interval, but publication must fence ownership and
recheck exact original rows and prefix/head, with atomic SQLite
replacement; crash-safe old evidence remains authoritative until commit.
No automatic assumption that a sealed block is trusted forever.
For true O(delta) audit, explicitly design and test trusted incremental
anchor/manifest, corruption and rollback detection, exact locator
uniqueness and independent full audit. Existing optional incremental
anchor proof code should be reused rather than add a second format.
Avoid replacing full audit by a cached success flag. Normal service
still DELETE/FULL; WAL/alternative cadence remain experimental.


### Certified infrastructure profile results

Both native profile jobs [46933776923](https://github.com/111ignore6/marketworld/actions/runs/46933776923)
at `92e3c8c` succeeded, including prior native differential and matched engine
gate tests. Separate phased workload: 12000 actions, 6000 fills, six cycles,
three rotated samples per policy, exact recovered state on both OSes.

| Platform/policy | Total seal s | Lifecycle s | actions/s | Max seal s | Sampled peak bytes | Retained bytes |
|---|---:|---:|---:|---:|---:|---:|
| Linux eager | 1.403573 | 3.823294 | 3138.655 | 0.333411 | 3926728 | 2019328 |
| Linux bounded | 0.913388 | 3.355575 | 3576.138 | 0.518456 | 5426304 | 2740224 |
| Windows eager | 1.671678 | 5.304883 | 2262.067 | 0.410553 | 3893768 | 2019328 |
| Windows bounded | 1.111841 | 4.825860 | 2486.603 | 0.636217 | 5310944 | 2740224 |

Six seals -> two; lifecycle throughput +13.94%/+9.93%; seal time
-34.93%/-33.49%. Maximum seal pause and retained/peak space worsen,
so no default promotion. Sampled peak is not hard quota. Exact final
economic state holds; physical block boundaries differ.

Separate instrumented samples (not timings above): both OSes eager
and bounded write paths perform 61134 Python sqlite3.Connection.execute
calls and 378 commit calls for 12000 actions; trace records 36378
SELECT, 54000 INSERT, 12000 UPDATE, plus transaction/pragma records.
SQLite trace repeats trigger executions, so do not equate trace counts
with independent Python or storage operations. Eager Linux write self
time execute 0.890 s, commit 0.227 s; Windows 1.546 s/0.412 s. Trace
callback has measurable overhead; use ranks and counts, not instrumented
wall time as uninstrumented throughput.

Eager -> bounded seal verification _matches_event_hash calls 54057 ->
30025, JSONEncoder.iterencode 108000 -> 60000, action_fingerprint
66000 -> 42000 (Linux). Eager Linux hash matching cumulative 1.423 s
(instrumented); Windows 1.730 s. Recovery prominent self-time hotspots
on both: JSONEncoder.iterencode, compact payload decode, varint decode,
checkpoint restore. Python JSON encoding and hash assembly are strong
native optimization candidates; byte-identical canonical hashing,
legacy hash versions and malformed inputs are mandatory differential
gates. Writing remains dominated by sqlite3 calls; prioritize fewer
cross-boundary operations, not just a new language. Compare fused
transaction command preparation/SQL, typed native hash verification
and incremental authenticated segment publication. Do not add a new
engine or weaken validation. Full Windows quality result separately
tracked.


## Canonical hash preparation and verified source-row fusion (2026-12-03)

Previous infrastructure-profile quality [46933776822](https://github.com/111ignore6/marketworld/actions/runs/46933776822)
confirmed successful on both OSes. Native infrastructure profiling
[46933776923](https://github.com/111ignore6/marketworld/actions/runs/46933776923)
identified Python JSON generation and repeated identity computation as
significant costs in seal/recovery; SQLite calls dominate write.

Local CPython isolated canonical encoding screen (seven alternating
samples; 30,002 identity arrays including Chinese, non-BMP Unicode,
quotes, controls, line separators and lone surrogate; compared exact
strings with original json.dumps configuration, including identical
UTF-8 errors for surrogate at the hash boundary):
 
| Identity encoder | Median s |
|---|---:|
| Original json.dumps | 0.107516 |
| Reusable JSONEncoder | 0.075704 |
| C encode_basestring plus fixed array assembly | 0.024702 |

The 30,000-list mixed empty/single-fill trade encoding workload
original/reusable medians 0.158397/0.087215 s. Identity-array string
encoding 4.35x, mixed-fill JSON 1.82x in isolation, excluding hash,
SQL, and market execution. CPython already provides the C escaper;
no extra library or compiler required.

Commit `773a431` reuses a fixed canonical JSONEncoder configuration,
specializes the three exact-string identity array in the v4 hash with
the standard C string escaper, and uses literal [] for absent fills
during audit. Fallback for other identity types, previous hash versions,
legacy compact matching and stored bytes remain. Tests cover Unicode
and malformed surrogate parity, canonical nested JSON, NaN rejection,
and concurrent use. Both V8 and V10 inherit the common hash optimization;
do not credit shared improvements as a relative V10-only advantage.

V10 online sealing now derives locator keys from the already bounded
source timeline rows after the exact typed decode roundtrip, rather
than selecting those rows again. Still uses the existing transaction,
hot preflight, deletion count, full post-chain/locator/foreign-key/
integrity audit and committed-head fence. No cache trust, no skipped
hash validation or change to persistent format. The source key list
is bounded by a block. Tests cover V9 and V10 with exact reopen
receipts and no extra source identity SELECT.

Commit `299b42f` adds a same-code paired benchmark: 8000 matched
actions/4000 fills, same copied genesis, 32-action WAL/FULL groups,
native codec, 256-row Zstd seal and full recovery, three alternating
repetitions. Reference reinstates prior general JSON construction,
identity array encoding, and redundant source-row selection. Both arms
retain the empty-fill fast path, so it is not included in this isolated
comparison. Reports write/seal/recovery/file bytes and exact recovered
state. Follow-up corrects a line length and precise tuple construction
for static checks. Native and full quality results pending at entry.
The next architectural milestone remains bounded two-stage seal
preparation/publication and externally anchored incremental audit,
not removal of complete audits by assumption.


## Two-stage seal preparation and exact-source atomic publication (2026-12-03)

Previous canonical fastpath quality [46934517558](https://github.com/111ignore6/marketworld/actions/runs/46934517558)
is confirmed green on both OSes. Native compound timing not yet verified.

`cb02160` introduces a bounded experimental PreparedSeal proposal,
produced in a separate query-only SQLite snapshot, closed before return.
No extra persistent file, format, external database, or dependency.
One plan covers at most 4096 timeline rows and 16 MiB aggregate
encoded/raw-column accounting; this is not an RSS bound.
Preparation holds no GroupWriter lock during compression. DELETE
readers may delay commits; WAL permits concurrent readers/writers but
actual concurrent online latency has not yet been measured.

Publication takes the existing exclusive writer lock and transaction,
checks cooperative ownership/data_version, runs full hot preflight,
validates run/version, current prefix and anchor, exact planned block
coverage and preparation-head hash. Additional appended actions are
allowed, provided the original history is intact. Every candidate block
is decoded, compared against the current source with exact values and
storage classes, and its locator keys derived from those verified rows.
The original atomic replacement, deletion counts, complete chain and
locator audit, FK/integrity checks and unchanged head fence remain.
A failure rolls back the entire batch and invalidates the writer;
no candidate authority persists. No incremental old-history trust.

`b48aa1d` adds tests for append between stages, digest, stale prefix,
source head, and exact metadata mismatch injected after the first block
was replaced, proving atomic rollback even for data outside event hashes.
A marker-triggered prepared-seal workflow compares inline vs prepared
publication on 4000 matched actions/2000 fills, 32-action groups,
WAL/FULL 256-page lab policy, Zstd 256-row blocks, three alternating
samples using the Python kernel, exact final economic recovery.
Reports preparation, publication and total wall time separately.
Publication includes lock acquisition, audit and commit; not measured
lock wait or concurrent HTTP latency. Original service remains inline
DELETE/FULL; no automatic promotion. Initial import-order Ruff issue
in [46934737918](https://github.com/111ignore6/marketworld/actions/runs/46934737918)
fixed in this commit. New quality and specialty results pending at entry.


Linux prepared-seal [46934804203](https://github.com/111ignore6/marketworld/actions/runs/46934804203)
at `b48aa1d` passed 26 tests and all exact-state paired samples. Median
inline/prepare+publish: publication 188.883/146.275 ms (-22.56%);
preparation 0/60.468 ms; total seal 188.883/206.743 ms (+9.46%);
recovery 158.536/156.524 ms; final retained 1224704 bytes both.
This is a tradeoff, not a net serial performance gain. Independent
read-only preparation may be useful for service responsiveness under WAL.
Added a controlled overlapping reader/writer regression: pause preparation
inside its read snapshot, commit another action before releasing the
preparation, then publish the unchanged older prefix and recover the
new head. The test demonstrates concurrency semantics, not latency.
Latest quality and Windows benchmark pending at this entry. No production
default change; no full incremental authentication or automatic worker.


## Session-local sealed semantic audit reuse (2026-12-03)

Prior prepared-seal [46934918524](https://github.com/111ignore6/marketworld/actions/runs/46934918524)
confirmed successful on both platforms, including the controlled pinned
WAL read-snapshot/append regression. Prior full quality
[46934918540](https://github.com/111ignore6/marketworld/actions/runs/46934918540)
green on both: 525 passed, 28 skipped, one warning, 127 checked source
files. Previous Windows prepared-seal [46934804203](https://github.com/111ignore6/marketworld/actions/runs/46934804203)
inline 331.749 ms vs publication 274.302 ms (-17.32%); preparation
116.694 ms, total 391.492 ms (+18.01%); equal retained bytes and state.
Still a tradeoff, not default promotion.

Existing external HMAC/MMR anchor commits to historical block digests,
but it does not prove that every currently stored old compressed byte
and every locator is unchanged. A fast append proof must not be used
as a substitute for those checks. Commit `13470cd` adds an experimental
session-local semantic summary cache, private opt-in only. For each
current block, verify coverage and predecessor, and on a hit recompute
its complete content digest including compressed bytes and metadata
against the digest verified during the prior semantic audit. On miss
run decode, exact event hashes and fill join validation. Summaries
contain last hash, original action keys, registration identities and
latest checkpoint marker. Freshly verify all locator mappings, total
cardinality, exact collision identities, complete catalog and hot chain
on every invocation. Full foreign-key and integrity checks during seal
remain. Fresh independent recoveries always take the original complete
audit path. No persisted trust, external anchor integration, or format
change. At most 256 summaries, 65536 timeline rows, 8 MiB logical
identity/metadata accounting, not an RSS limit; when full, do not
evict admitted prefix entries just to cache a scan tail. Changed
blocks must revalidate. Corruption retaining an old claimed digest
and missing current locator mapping regression cases for V9 and V10;
rollback followed by independent recovery must succeed.

`cf9a858` adds same-genesis, 12000 matched actions, 6000 fills, six
seals, 32-action groups, WAL/FULL lab policy, 256-row Zstd blocks,
three alternating samples (Python kernel) with or without cache.
Tracks seal and lifecycle seconds, reused/fully verified row counts,
logical summary bytes, retained DB and independent recovered state.
No full control row counter (zero means uninstrumented). Latest
specialty and quality pending. This approach still scans and hashes
all historical compressed bytes and rechecks all locators, so it is
not asymptotically O(delta) I/O or a substitute for external rollback
protection. The next goal is measured benefit on larger histories
and native kernel, with bounded memory, before any runtime decision.


Linux seal-audit-cache [46935206794](https://github.com/111ignore6/marketworld/actions/runs/46935206794)
at `cf9a858` passed 28 specialty tests and all exact recovery comparisons.
Six-seal median full/summary: seal 1.309952/0.821125 s (-37.32%);
lifecycle 3.390720/2.844474 s (-16.11%, throughput +19.20%);
independent recovery 0.672500/0.669717 s; retained bytes 1904640 both.
Summary counters: 30040 reused rows, 12011 fully checked sealed rows
(total 42051 sealed-row semantic checks without reuse, -71.44% for
the memoized portion); excludes independent hot preflight and final
recovery. Retains 12011 rows of summaries, logical 484095 bytes
(not process RSS). No reduction in seal count. This is Python-kernel
WAL/FULL experiment, not V8/V10 parity or native throughput.
The preceding core cache quality [46935158103](https://github.com/111ignore6/marketworld/actions/runs/46935158103)
Linux passed; benchmark line length failure at `cf9a858` fixed in
`e8a0abd`. Windows specialty and latest full quality pending at entry.

## Cache saturation certification (2026-12-03)

The 12k specialty run 46935206794 is confirmed successful on Linux and Windows; Windows timing not retrieved. Commits 035092b and 40821fa add independent block/row/byte budget saturation regression tests and enforce/report admission budgets and hit/miss counts in the paired benchmark. The 80k-action, ten-seal comparison crosses the 65536-row budget, subject also to the block and logical byte limits. No production policy or storage format change. New results pending; no million-action performance claim.

## Seal growth instrumentation (2026-12-03)

Commits 53f3fdd and 0b2505e measure cumulative compressed payload bytes rehashed on candidate cache hits, admission rejection attempts, and per-cycle seal timings. Digest bytes exclude metadata, cache misses, locator scans and SQLite integrity checks; they are not total disk I/O. Admission rejections count attempts, not distinct blocks. Per-cycle samples remain separate from scalar medians. Commit e0dc057 requests the 80k-action cross-budget comparison again with these metrics. No production policy, format or cryptographic verification changes; no new measured speedup. The previous 80k request returned no push workflow runs through the available API. Next use the growth profile to separate semantic work from byte hashing and locator validation before considering an authenticated incremental publication design.

## 本机 Windows 基线与组执行验证（2026-12-03）

起始代码为 `bd58f0d`（`work/storage-next`）。测试环境为 Windows 10、Core i5-13500H（12 核/16 线程）、Python 3.12.0、SQLite 3.42.0。本机数据用于同机配对和热点定位，不与 GitHub 托管 Linux/Windows runner 的绝对数值直接比较。

常规网关样本可用以下命令复现：

```powershell
python -m marketworld.benchmarks.profile --pairs 1000
```

该匹配工作负载完成 2,000 个持久化动作和 1,000 笔成交，吞吐为 2,581 actions/s；动作 P50/P95/P99 为 0.388/0.502/0.895 ms。独立重启重放耗时 0.532 s（3,759 actions/s），哈希链验证 0.103 s；Python 跟踪峰值分配在动作阶段为 0.559 MB、重放阶段为 1.027 MB。主数据库增量为 651,264 B（325.6 B/action），关闭后数据库为 700,416 B。动作完成、检查点和关闭前数据库/WAL/SHM 总计 4,832,904 B。纯内存市场路径为 52,592 actions/s，该值不包含持久化，也不代表 API 或持久化网关吞吐。

批量身份探测实验命令：

```powershell
python -m marketworld.benchmarks.action_probe_compare --workdir runtime/v10-baseline/action-probe --pairs 2000 --repeats 3
```

相同代码、32 动作/组、FULL/DELETE 持久性、三轮交替样本和独立恢复末态比较：

| 路径 | 中位吞吐 | 持久化阶段身份查询 | 保留数据库 |
|---|---:|---:|---:|
| 不消费事务内缺失证明 | 4,756 actions/s | 4,000 | 1,183,744 B |
| 消费证明并保留追加头栅栏 | 5,199 actions/s | 0 | 1,183,744 B |

本机样本中位吞吐提升 9.3%，恢复末态和文件大小完全一致。该实验只衡量省去第二次身份查询的效果，不构成 HTTP 或全引擎提速结论。

组大小实验命令：

```powershell
python -m marketworld.benchmarks.group_commit_compare --workdir runtime/v10-baseline/group-commit --pairs 2000 --repeats 3
```

4,000 动作、三轮轮换、保持 FULL/DELETE 的结果：

| 每组动作上限 | 中位吞吐 | 组确认 P95 | 保留数据库 |
|---:|---:|---:|---:|
| 1 | 370 actions/s | 3.09 ms | 1,183,744 B |
| 8 | 2,454 actions/s | 4.09 ms | 1,183,744 B |
| 32 | 5,221 actions/s | 6.93 ms | 1,183,744 B |
| 128 | 7,300 actions/s | 19.20 ms | 1,183,744 B |
| 256 | 7,835 actions/s | 37.58 ms | 1,183,744 B |

每轮独立恢复状态均一致。该本机组提交实验中，256 笔组比单笔组快 21.2 倍，组确认 P95 也高 12.2 倍。它测量显式操作者组，不测独立 HTTP 到达延迟或自动调度；组大小需要按确认延迟目标选择。

对 1,000 对常规性能样本运行 `cProfile` 后，排除导入/启动的业务热点主要位于参与者动作执行与持久化。持久化子步骤累计：`record_action` 0.805 s、payload 编码 0.233 s、回执解码 0.182 s、请求指纹 0.169 s、紧凑事件哈希 0.139 s；两次 RunManager 恢复共 1.539 s，市场订单执行共 1.197 s。剖析器显著增加总耗时，这些累计时间用于排序热点，不用于推算请求延迟。数据支持继续测量粗粒度批量编码和市场执行边界，再决定是否增加压缩或索引层。

起始代码全量本机质量结果为 533 passed、28 skipped、1 条依赖弃用警告；Ruff 与 mypy 通过。原生 block kernel 和 storage-lab 适配器未安装，因此对应测试被跳过；本机没有 Rust 工具链，暂无原生内核性能数据。起始 revision 的 GitHub 双平台质量任务只因 1 处超长行和 1 处导入顺序失败；两处格式问题已在后续提交修复，须以新 CI 结果确认。

### 事务组运行状态写回合并

`_HybridWriteStore` 在 action group 内先保留逐条时间线 INSERT 和触发器维护的 `head_sequence/head_hash`；只把 `runs.status/current_tick/updated_at` 从每动作一次延迟到组提交前一次。唯一约束、幂等查询、追加头校验、事件哈希顺序与外层原子事务保持原样。组内失败不会运行状态写回，整个交易组照旧回滚。

`test_group_coalesces_run_status_update_and_recovers_exactly` 用 SQLite trace 验证五笔新动作只执行一次状态更新，并在独立恢复中验证持久化结果。Ruff、mypy 和完整套件通过（534 passed、28 skipped、1 warning）。

同机前后各进行 4,000 动作、三轮组大小轮换的 FULL/DELETE 对比；每组各自独立恢复且数据库文件均为 1,183,744 B：

| 组大小 | 修改前中位 actions/s | 修改后中位 actions/s | 变化 | P95 确认延迟（前/后） |
|---:|---:|---:|---:|---:|
| 1 | 370 | 388 | +4.9% | 3.09/2.89 ms |
| 8 | 2,454 | 2,449 | -0.2% | 4.09/4.12 ms |
| 32 | 5,221 | 5,491 | +5.2% | 6.93/6.78 ms |
| 128 | 7,300 | 8,069 | +10.5% | 19.20/17.93 ms |
| 256 | 7,835 | 8,999 | +14.9% | 37.58/29.39 ms |

前后为同机连续实验、各自三次重复，工作负载与耐久级别相同，但旧版与新版样本没有逐轮交错，因此先视为局部证据。收益随组大小上升，符合减少状态 UPDATE 次数的预期；更大的交错配对和异质负载实验仍需执行。它只影响显式事务组/多动作写入，不代表单请求 HTTP 的吞吐增长。

## 本机 V8/V10 同源小规模门禁（2026-12-03）

复现命令：

```powershell
python -m marketworld.benchmarks.engine_gate --workdir runtime/v10-baseline/engine-gate --pairs 1000 --cycles 2 --codec zstd --block-rows 256
```

该样本使用同一初始世界和有序匹配动作，每引擎累计 4,000 个 durable actions；组大小 32、FULL 同步。WAL 对照使用 256 页自动检查点并在关闭时截断。V10 每周期额外封存并验证。两周期数据跨增长历史取中位数，精确回执与最终状态指纹一致；这是同机小样本筛查，不能替代百万规模认证。

| 配置 | 引擎 | 写入 actions/s | 独立恢复 s | 生命周期 s | 保留字节 |
|---|---|---:|---:|---:|---:|
| DELETE/FULL | V8 | 5,513 | 0.106 | 0.417 | 841,728 |
| DELETE/FULL | V10 | 5,131 | 0.143 | 0.583 | 741,376 |
| WAL/FULL | V8 | 7,906 | 0.104 | 0.307 | 841,728 |
| WAL/FULL | V10 | 7,328 | 0.149 | 0.541 | 741,376 |

本样本中 V10 保留库小 11.9%；DELETE 下写入慢 6.9%、恢复慢 34.7%、生命周期慢 39.7%；WAL 下写入慢 7.3%、恢复慢 42.9%、生命周期慢 76.2%。V10 重试组中位耗时也更高（DELETE 5.45 ms 对 1.05 ms，WAL 5.50 ms 对 0.99 ms）。这 11.9% 来自 4,000 durable actions 的本机筛查，不代表百万级存储结果，也没有达到 80% 目标（候选文件族需降到同源 V8 的 20%）。这确认当前代码仍未达到“综合性能超过 V8”的要求；差距主要落在生命周期/封存与独立恢复，接下来需把封存和恢复分阶段剖析，并在复杂工作负载及更大历史上验证。

## V8/V10 workload-shape storage screen (2026-12-03)

`engine_gate` now accepts `--workload matched|resting|cancel|mixed|multi` and compares one generated action stream through V8 reference and V10, preserving 32-action groups, FULL sync, checkpoint/restart and exact receipts/state. `multi` uses four participants and two instruments; `mixed` cycles through matched, non-crossing resting orders, and submit/cancel pairs. Example:

```powershell
python -m marketworld.benchmarks.engine_gate --workdir runtime/v10-matrix/multi --pairs 1000 --cycles 2 --block-rows 256 --workload multi
```

Local 4,000-action screens on the same Windows host, with two growing cycles, show the V10 retained file-family reductions below. All four representations recovered to identical final economic state; every V10 arm still had lower write throughput, slower independent recovery, and longer lifecycle time in this small sample.

| Shape | V8 retained B | V10 retained B | V10 reduction | Reduction target |
|---|---:|---:|---:|---:|
| Matched | 841,728 | 741,376 | 11.9% | 80% |
| Resting | 796,672 | 731,136 | 8.2% | 80% |
| Cancel | 911,360 | 786,432 | 13.7% | 80% |
| Mixed | 858,112 | 759,808 | 11.5% | 80% |
| Multi-participant / multi-instrument | 872,448 | 763,904 | 12.4% | 80% |

These are 4k-action feasibility screens, not million-scale storage certifications. At this checkpoint, the 1m matched baseline remained 331,878,400 B for V8 and 139,292,672 B for V10 (58.0% lower). The separately verified 71,283,415 B full archive was 78.5% below V8 but was not the V10 live-store representation. The subsequent V11 offline candidate result is recorded below.

## V11 million-action storage target achieved (2026-12-03)

GitHub Actions run [46961481934](https://github.com/111ignore6/marketworld/actions/runs/46961481934) certified one million durable actions (500,000 matched pairs) on one deterministic source using direct V11 construction, Zstd, a 100% sealed prefix, hashless range blocks and a single-run fingerprint locator. Independent recovery and complete archive table digests matched exactly. The candidate is still an offline research format, not the online V10 writer.

### Online V10 hashless-seal opt-in (Windows, 2026-12-03)

`hashless_online_seal_compare.py --workload matched --pairs 5000 --repeats 3`
compared three alternating runs from the same synthetic V10 source (10,000
durable actions, 5,000 fills). Both arms used the same FULL/DELETE writer
durability, Zstd, complete pre/post seal verification and independent recovery.
The new opt-in writes hashless v2 ranges; recovery reconstructs every event
hash from the full typed evidence and verifies each range digest and anchor.

| Measure | Stored hashes | Reconstructed hashes | Change |
|---|---:|---:|---:|
| Retained database file family | 3,481,600 B | 3,444,736 B | -1.06% |
| Seal wall time, median | 1.191 s | 1.328 s | +11.5% |
| Seal CPU time, median | 1.172 s | 1.328 s | +13.3% |
| Independent recovery, median | 0.715 s | 0.847 s | +18.4% |

All six runs independently recovered the exact same state. This is a small
storage trade-off, not progress that can be extrapolated to the 80% target.
Keep the option explicit and disabled by default; measure it on larger and
heterogeneous workloads before considering normal use. It does not change the
schema version, locator layout or market evidence contract. Reproduction uses
`python -m marketworld.benchmarks.hashless_online_seal_compare --workdir
runtime/hashless-online --pairs 5000 --workload matched --repeats 3`.

The 80% requirement remains: complete independently recoverable V10 persistent
file family at or below 20% of matched V8 after equivalent checkpoint/close.
The 80.4% result above remains an offline V11 research candidate. The initial
10k online V11 writer smoke result follows; million-scale integration and
versioned migration are still unmeasured.

### Online V11 single-run locator smoke certification (Windows, 2026-12-03)

`online_locator_compare.py --workload matched --pairs 5000 --repeats 3`
compared V10 and V11 candidates built from the same 10,000-action V8 source,
then sealed through the V10 group writer with identical Zstd/hashless v2 blocks,
FULL/DELETE durability and independent recovery. The V11 runless locator now
works with the same V10 service, group append, idempotency, prepared/direct
seal and full recovery code paths. No V10 data is migrated or changed.

| Measure | V10 run-id locator | V11 runless locator | Change |
|---|---:|---:|---:|
| Retained file family | 3,444,736 B | 3,428,352 B | -0.48% |
| Online seal, median | 0.635 s | 0.647 s | +1.9% |
| Independent recovery, median | 0.786 s | 0.785 s | -0.2% |

The hosted Linux/Windows repeat [46993967504](https://github.com/111ignore6/marketworld/actions/runs/46993967504) also passed all three alternating samples on each platform with exact state equality. The retained files were 3,444,736 B (V10) and 3,428,352 B (V11), a 0.48% reduction on both platforms. Median online seal was 0.534/0.530 s on Windows (-0.8%) and 0.479/0.473 s on Linux (-1.3%); independent recovery was 0.652/0.661 s on Windows (+1.4%) and 0.629/0.634 s on Linux (+0.7%). This confirms cross-platform correctness and small locator-size savings, not an overall throughput gain.

All three alternating samples recovered identical states. Both files exceed
the 10k V8 source (3,387,392 B), so this small scale does not meet the storage
target. The locator saving is expected to scale with action count, but the
million-action online result is unmeasured. V11 remains opt-in and isolated;
no format changes happen automatically. `marketworld migrate-v11 --database
<v10-source> --output <new-v11-file>` creates a separately verified V11 copy
and retains the V10 source. Any external V10 anchor must be reissued for the
new schema. Migration has only small-scale correctness coverage so far; the
million-action migration result is unmeasured. A dedicated staged certification
now measures full-seal V10 construction, copy migration, byte-preserved source,
independent V11 recovery, file-family size and sampled disk/RSS at the pinned
million workload; its scale result remains pending. Reproduction uses
`python -m marketworld.benchmarks.online_locator_compare --workdir
runtime/online-locator --pairs 5000 --workload matched --repeats 3`.
The dedicated migration certification command is
`python -m marketworld.benchmarks.v11_migration_certification --workdir
runtime/v11-migration --pairs 500000`; it is intended for the bounded hosted
runner; use fewer pairs for a local smoke after checking memory and disk headroom.

| Representation | File bytes | Change from V8 |
|---|---:|---:|
| V8 source | 331,878,400 | — |
| V9 (90% prefix) | 156,348,416 | -52.9% |
| V11 (100% prefix, no post-build VACUUM) | 65,024,000 | -80.4% |
| Full cold archive | 71,276,117 | -78.5% |

The V11 database has 977 sealed blocks and 1,000,000 action locators. `sealed_blocks` occupies 41,107,456 B, the run-id-free fingerprint rows 18,706,432 B, and checkpoints 5,083,136 B; remaining objects are each 4,096 B. The V11 file is below the 80% target ceiling of 66,375,680 B by 1,351,680 B. VACUUM is not needed to cross the target; a separate post-build VACUUM comparison measured a further 2.53% reduction at a higher peak disk cost below. V8 durable write throughput was 5,160 actions/s, and sampled workspace peak was 956,476,431 B. The 1 GB workspace gate passed, with limited headroom.

The pre-optimization V11 direct recovery took 90.03 s and 252,485,632 B peak RSS; exact recovery passed, but this misses the 30 s stretch target. A local 10k-action cProfile on the same full-prefix hashless V11 shape found 2.149 s end-to-end recovery and 0.496 s in `verify_hash_chain`. Range decoding already reconstructed and checked every v2 event hash, so recovery redundantly recomputed each sealed hash. A verified-catalog fast path now skips only that duplicate per-event SHA work when every sealed block is v2 and the full prefix is decoded; hot events and v1 blocks retain per-event checks. Regression instrumentation confirms zero redundant hash checks over a fully sealed prefix and exactly one check per hot event on a partial prefix.

The million-action run [46965034460](https://github.com/111ignore6/marketworld/actions/runs/46965034460) completed with exact archive tables and recovered state. Direct V11 recovery fell from 90.03 s to 79.24 s (-12.0%) with 262,553,600 B recovery-process peak RSS. It remains about 2.0x the matched V8 full recovery (39.67 s) and misses the 30 s target. V8 durable write throughput was 5,560 actions/s; sampled P50/P95/P99 action latency was 0.139/0.186/0.285 ms. The 65,024,000 B V11 file remains 80.4% smaller than V8. The sampled workspace peak was 956,456,915 B. This certifies the duplicate-hash optimization at this workload; it does not meet the recovery performance goal or promote V11 to production.

The follow-up post-build VACUUM run [46962547370](https://github.com/111ignore6/marketworld/actions/runs/46962547370) reduced V11 from 65,024,000 B to 63,381,504 B (-2.53%); both candidates independently recovered exactly. The vacuumed file is 80.9% smaller than V8, but the sampled workspace peak rose to 1,019,958,007 B and crossed the 1 GB gate. Keep VACUUM optional and out of the default scale path; the no-VACUUM candidate already meets the 80% size goal and stays within the disk budget.

## Transaction-local group append-head reuse (2026-12-03)

The 10,000-action paired lab command is:

```powershell
python -m marketworld.benchmarks.group_head_reuse_compare --workdir runtime/group-head-reuse --pairs 5000 --repeats 5
```

On the same Windows host, five alternating copies used 256-action groups, batch identity-absence proofs and identical FULL/DELETE durability. The timing samples excluded SQL tracing; separate diagnostic copies counted fused head/anchor reads. Exact independent recovery matched in every arm.

| Path | Median group-write time | Median write throughput | Fused head reads (separate trace run) |
|---|---:|---:|---:|
| Read the actual append head for every action | 0.943 s | 10,602 actions/s | 10,080 |
| Reuse transaction-local head; verify SQLite at group commit | 0.906 s | 11,044 actions/s | 120 |

The measured write phase improved 4.2%; fused head queries fell 98.8%. The separate traced run covers eight groups: batch-reader admission and begin/end head checks remain, while per-action fused reads disappear. The result applies to this local `GroupWriter` workload and is not an HTTP-throughput claim. A test injects a same-transaction out-of-band head change; the final SQLite fence rejects it and rolls the group back. The benchmark writes `group-head-reuse.json` beneath its requested work directory.

## Group-level bulk persistence (2026-12-03)

`_HybridWriteStore.action_group` now stages ordered timeline rows and fills inside the existing FULL/DELETE transaction, emits timeline rows in bounded multi-row INSERTs of at most 64 actions, and flushes normalized trade rows in batches of at most 512. Same-group idempotency and receipt reads use a transaction-local action overlay. Before commit, SQLite's actual head/tail check still runs; failure rolls the entire group back. The single-row fallback remains available to non-group callers.

Reproduce the 10,000-action paired comparison with:

```powershell
python -m marketworld.benchmarks.group_persistence_compare --workdir runtime/group-persistence --pairs 5000 --repeats 5
```

The initial five-repeat implementation pass on the Windows/Python 3.12 host used the same V10 source copy, 256-action groups, identity absence batching, and FULL/DELETE durability. Timing excluded SQL tracing; both arms reused the already-certified transaction-local head. Every arm passed independent recovery and returned exactly equal recovered state.

| Persistence path | Median write time | Median throughput | Unique traced timeline INSERT shapes | Maximum actions per INSERT |
|---|---:|---:|---:|---:|
| Per-action INSERT | 0.926 s | 10,799 actions/s | 10,000 | 1 |
| Group-staged multi-row INSERT | 0.834 s | 11,987 actions/s | 157 | 64 |

On the current Windows/Python 3.12 development host, the matched workload measured 11,444 actions/s with bulk persistence versus 11,152 with per-action INSERT (+2.6%). A second local mixed run (resting orders/cancels, stale-revision rejects and two fill sizes) measured 13,216 vs 11,430 (+15.6%).

The current code was measured on fresh hosted Linux and Windows runners with five alternating 10,000-action samples per arm and exact independent recovery. Run [46977389523](https://github.com/111ignore6/marketworld/actions/runs/46977389523) also records each 256-action group acknowledgment time (40 groups per sample). The table shows median throughput and the median per-run group latency percentiles; each latency cell is `per-action -> group-bulk`.

| Platform | Scenario | Per-action -> bulk throughput (actions/s) | Gain | Group P50 (ms) | Group P95 (ms) | Group P99 (ms) |
|---|---|---:|---:|---:|---:|---:|
| Ubuntu | Matched | 12,048 -> 12,604 | +4.6% | 21.12 -> 20.12 | 21.68 -> 20.65 | 22.05 -> 21.90 |
| Ubuntu | Mixed | 14,175 -> 15,048 | +6.2% | 17.90 -> 16.90 | 18.41 -> 17.40 | 18.75 -> 18.49 |
| Windows | Matched | 6,005 -> 7,019 | +16.9% | 42.17 -> 36.02 | 44.78 -> 37.77 | 47.54 -> 42.82 |
| Windows | Mixed | 6,628 -> 7,845 | +18.4% | 38.08 -> 32.29 | 40.68 -> 34.23 | 44.93 -> 36.74 |

All arms independently recovered exact equal state and reduced distinct timeline INSERT shapes from 10,000 to 157 (maximum 64 rows per statement). Earlier run [46975113008](https://github.com/111ignore6/marketworld/actions/runs/46975113008) had substantial shared-runner noise, including an anomalously slow Ubuntu matched arm; [46976255627](https://github.com/111ignore6/marketworld/actions/runs/46976255627) and the latency run both showed modest positive throughput deltas. Keep the path experimental until more controlled cycles and larger workloads confirm the effect. P99 has only 40 group samples per timing pass, so its nearest-rank estimate is coarse and effectively near the maximum; these are group-ack times, not per-action or HTTP request latency.

The mixed workload has 7,500 accepted actions, 2,500 stale-revision rejected actions, and 2,500 trade records per 10,000-action sample. Trace timing is discarded because SQLite repeats parent statements for trigger execution; SQL shape counts are deduplicated. Reproduce either scenario with `--scenario matched` (default) or `--scenario mixed`. Artifacts remain ignored under `runtime/` locally and attached to workflow runs. These runs do not measure API throughput, per-action network latency or million-action online writing.

A Windows cProfile of the 10,000-action comparison showed the SQL shape diagnostic reparsed expanded INSERT strings on every trigger trace: `_values_row_count` ran 70,157 times and consumed 68.56 s of the 124.04 s instrumented process. The timing arm itself had SQL tracing disabled; profiled throughput is discarded. The diagnostic now caches row counts by exact expanded SQL string and reports parser-call count. On a repeat, calls fell to 10,157 (157 bulk statements and 10,000 single-row statements), parser time fell to 0.725 s, and the instrumented comparison took 19.30 s; both arms still independently recovered identical state. This improves benchmark diagnostics only. With tracing disabled, the profiler attributed cumulative instrumented cost chiefly to `GroupWriter.commit` (7.67 s across four 10,000-action samples), `RunManager._idempotent` (6.27 s) and five independent recoveries (6.25 s). These cProfile numbers guide the next investigation; they are not throughput measurements or a production speedup claim.

### Storage target follow-up: block policy and compression-level probes

On this Windows/Python 3.12 host, a same-source 10,000-action block-policy screen compared five V10 candidates (5,000 fills, 90% sealed, exact rows, recovered state and 544 identity probes). The 4,096-row Zstd candidate was the smallest at 1,388,544 B versus 1,433,600 B at 1,024 rows (-3.1%), but random probe median regressed from 2.78 s to 12.44 s; the 256-row candidate used 1,482,752 B and probed in 0.81 s. Recovery medians stayed near 0.462 s. This small result rejects raising the default block size as a storage-only change: it saves too little and materially worsens sampled lookup latency. The run was 10k actions and is not a scale claim.

An isolated encoder probe reused the exact 10k-action source ranges and recompressed identical decoded Zstd payloads at levels 3/6/9/12/15/19. Payload bytes were 715,415 / 709,947 / 707,263 / 707,237 / 699,281 / 680,725. Level 19 reduced these payloads 4.85% versus level 3, with encode time rising from 0.004 s to 0.306 s for this small set. A second same-source end-to-end probe retained exact restore/recovery checks: full `.mwn` archive was 734,611 B at default level 3 and 704,812 B at level 19 (-4.06%); create-and-verify time rose 0.924 s to 1.279 s (+38.4%). Direct V10 candidate was 1,433,600 B and 0.396 s build at level 3 versus 1,396,736 B and 0.716 s at level 19 (-2.57%, +80.6% build time); independent recovery remained 0.465/0.451 s. This is one 10k-action feasibility sample, not a million-scale result. Level 19 is not accepted as a default: it misses the 80% candidate target and raises sealing/build CPU substantially. Codec-level choice is not yet recorded in the v1 format metadata, so any integration needs an explicit reproducibility/versioning decision.

`engine_gate` and the million-action certification now report persistent main/WAL/SHM/journal bytes, SQLite page count, page size and freelist count for every database representation. When the runtime SQLite build exposes `dbstat`, they also report per-table/index page bytes; otherwise that optional object breakdown is null. This makes the next storage experiment able to separate compressed evidence, locators, remaining tables and page overhead instead of inferring the source of the 80% gap from total file length.

### Million-action object breakdown and hashless block prototype

The one-million-action certification on `f409643` completed successfully on Ubuntu CI (500,000 matched pairs, 1,000,000 durable actions, 1,000,007 timeline rows; exact archive tables and independent states). The fresh file lengths were V8 331,878,400 B, V9 156,311,552 B, V10 139,259,904 B, and complete `.mwn` archive 71,277,994 B. V10 is 58.0% smaller than V8; the 80% V10 limit is 66,375,680 B. The archive is 78.5% smaller but is a cold archive, not the V10 live candidate.

SQLite `dbstat` on that same V10 candidate attributes 68,218,880 B to `sealed_blocks`, 33,030,144 B to `sealed_action_fingerprints`, 21,561,344 B to the remaining hot `timeline`, 5,853,184 B to hot `action_trades`, 5,308,416 B to the hot timeline index, and 5,083,136 B to checkpoints. The first two objects alone consume 72.7% of the candidate. This gives the next redesign two concrete costs: compressed blocks still store random 32-byte event hashes per row, and the locator repeats the same run ID for every fingerprint row. The 90%-sealed candidate also retains a 10% hot suffix.

An opt-in hashless range-block v2 prototype now encodes `previous_hash` with a one-byte presence marker and omits each stored `event_hash`. Decode recomputes the original versioned event hash from the exact event/trade rows, restores stored predecessor markers, checks the block head, and continues the existing full V10 recovery and evidence verification. The separately versioned `.mwn` archive v2 uses the same reconstruction and still checks the original six-table manifest digest. V1 remains the default and is unchanged.

On one Windows 10,000-action source (90% sealed, Zstd, compact locator), the V10 candidate fell from 1,433,600 B to 1,118,208 B (-22.0%); exact recovered state and raw rows matched. Build time rose 0.390 s to 0.485 s (+24.6%), and independent recovery rose 0.457 s to 0.628 s (+37.6%) in one sample. The block-level payload probe had shown 47.1% savings on timeline blocks, but the candidate-level figure is the relevant total. This is an opt-in prototype, not a million-scale result or production default. A small run can even grow because range metadata and SQLite page granularity dominate; it is unsuitable below meaningful history sizes without an adaptive threshold.

On the same Windows 10,000-action certification profile, the 100%-sealed hashless V10 candidate was 884,736 B versus 3,198,976 B for V8 (-72.3%). Build was 0.652 s and independent V10 recovery 0.867 s, versus 0.380 s for V8 recovery; exact raw evidence, metadata, and recovered state matched. This is a single four-instrument synthetic feasibility run: it demonstrates that full sealing materially reduces the small candidate, while also showing a recovery regression. Windows SQLite exposed no `dbstat` breakdown and RSS sampling was unavailable; the 9.66 MB sampled workspace peak includes retained variants and is not peak process memory or isolated staging.

The second certification completed on the same one-million source with `python -m marketworld.benchmarks.million_certification --workdir runtime/million-hashless --pairs 500000 --codec zstd --construction direct --omit-chain-hashes --seal-percent 100`. It reports file-family and per-object page sizes alongside exact recovery; detailed results follow.

The first 1,000,000-action hashless certification completed successfully on Ubuntu CI in run [46955583058](https://github.com/111ignore6/marketworld/actions/runs/46955583058). It used the pinned four-instrument matched-pair source, Zstd, FULL durability, a 90% sealed prefix, compact V10 locator and independent recovery. V8 was 331,878,400 B, V9 156,327,936 B, V10 hashless 108,003,328 B, and the v1 cold archive 71,274,201 B. Hashless saved 31,256,576 B (22.4%) against the earlier 90%-sealed V10 v1 result, bringing V10 to 67.5% below V8; the 80% limit is 66,375,680 B, so the candidate misses by 41,627,648 B. Exact archive tables, state fingerprints, direct recovery, raw evidence and metadata matched.

At 90% sealing, V10's 36,999,168 B `sealed_blocks` and 33,030,144 B `sealed_action_fingerprints` dominated. The 10% hot suffix cost 21,561,344 B timeline rows, 5,308,416 B timeline index and 5,853,184 B trades; checkpoints cost 5,083,136 B. The follow-up full-prefix result is below. V10 direct recovery took 103.66 s versus 46.99 s for V8 recovery and 72.38 s for V9 direct recovery (same source, full semantic verification). V8 generation throughput was 4,178 actions/s on this Ubuntu runner, below the 5,000 gate; this is the V8 writer result and does not measure V10 online writes. Sampled workspace peak was 999,403,992 B and V10 recovery peak RSS 278,048,768 B. V10 remains an offline candidate, not an online writer or production default.

The 100%-sealed hashless V10 run [46956537718](https://github.com/111ignore6/marketworld/actions/runs/46956537718) completed successfully with exact state and archive-table matches. V8 remained 331,878,400 B; V9 was 156,319,744 B; V10 fell to 83,148,800 B (74.95% below V8), still 16,773,120 B above the 80% limit. Full sealing removed the hot timeline, index and trades, leaving 41,103,360 B sealed blocks, 36,814,848 B fingerprint locator and 5,083,136 B checkpoints. V10 direct recovery was 56.32 s versus 24.56 s for V8 (same source and complete semantic checks); recovery RSS was 257,011,712 B versus 288,362,496 B, a 10.9% reduction, below the 30% memory target. V8 generation reached 7,052 actions/s (5,000 gate passed; 10,000 stretch gate missed). Sampled workspace peak was 974,568,700 B, below the 1 GB gate but close; it includes all retained stage files. This confirms full sealing helps storage while the run-ID-free V11 locator remains necessary to attempt the 80% gate.

On one local 10,000-action source, a full-prefix hashless V11 locator candidate was 720,896 B versus 884,736 B for full-prefix hashless V10 (-18.5%). The two independently recovered to identical state. Separate 32-action tests verified V11-to-V8 rehydration, exact evidence and forced fingerprint collisions. Its one-run lookup and batch-verification query plans searched the `(fingerprint,sequence)` primary key and the `sealed_prefix` key without a full locator scan. One V11 build/recovery took 0.537/0.682 s; Windows RSS sampling was unavailable. A post-build `VACUUM` on a copy reduced the V11 file by 20,480 B (2.84%, 0.007 s in this sample); full recovery and V8 rehydration still matched. This is a small feasibility result, not a million-scale or production result; it justifies measuring a compacted V11 candidate at scale.

### Transactional request-fingerprint encoding

The Windows and Ubuntu infrastructure profiles show `RunManager._idempotent` processing each new action and rebuilding sorted JSON for its request fingerprint; the same action payload is then encoded again into the compact storage representation. A fixed-shape encoder now writes the existing canonical JSON bytes directly for exact submit/cancel payloads. It falls back to the standard JSON encoder for any extra key, missing field, or unsupported value, so non-action events and unusual payloads keep their previous behavior.

The reproducible paired benchmark is `python -m marketworld.benchmarks.request_fingerprint_compare --workdir runtime/request-fingerprint --pairs 5000 --repeats 5 --scenario mixed`. The latest hosted run [46984410039](https://github.com/111ignore6/marketworld/actions/runs/46984410039) completed five alternating 10,000-action FULL/DELETE samples on both operating systems with exact independent recovery. Median GroupWriter throughput and median 256-action acknowledgment P50/P95/P99 were:

| Platform | Reference → specialized actions/s | Gain | Group P50 (ms) | Group P95 (ms) | Group P99 (ms) |
|---|---:|---:|---:|---:|---:|
| Ubuntu | 12,299 → 12,887 | +4.8% | 20.55 → 19.81 | 21.12 → 20.18 | 26.11 → 20.49 |
| Windows | 4,968 → 5,090 | +2.5% | 50.83 → 49.85 | 54.95 → 53.60 | 59.59 → 58.59 |

Both arms independently recovered the same exact state (7,500 accepted actions, 2,500 stale-revision rejections and 2,500 trades); retained database size was identical at 3,719,168 B. The 40 group acknowledgments per sample make P95/P99 coarse nearest-rank estimates. These are group-level timings, not per-action or API latency. No persistence bytes, durability mode or transaction semantics changed. The benchmark uses one synthetic mixed workload and does not establish engine-wide or million-action gains. The workflow uploads the full platform JSON artifacts.

The same profile counted 72,000 compact uvarint encodes per 12,000-action write sample. A one-byte direct-return candidate passed boundary, invalid-input, and integer-subclass compatibility checks. However, its five-repeat 10,000-action FULL/DELETE mixed-workload comparison did not show a repeatable cross-platform gain: paired median throughput changed +1.6% on Ubuntu and -1.0% on Windows, with equal retained bytes and exact independent recovery. A much larger local microbenchmark gain did not transfer to the engine workload, so the fast path and its CI target were removed; the original varint loop remains.

The profile also measured 12,000 `datetime.strftime` calls at 0.100 s on Windows and 0.046 s on Ubuntu for the write phase. `_timeline_now` now formats the same compact UTC second from datetime fields, preserving the stored `YYYYMMDDTHHMMSSZ` form; fixed-date regression tests compare its output to the prior formatter. The paired benchmark's `--target timeline-timestamp` mode uses the same 10,000-action mixed FULL/DELETE workload. Hosted run [46984410039](https://github.com/111ignore6/marketworld/actions/runs/46984410039) measured five alternating samples per platform:

| Platform | `strftime` → field formatter actions/s | Gain | Group P50 (ms) | Group P95 (ms) | Group P99 (ms) |
|---|---:|---:|---:|---:|---:|
| Ubuntu | 12,464 → 12,944 | +3.8% | 20.25 → 19.69 | 20.68 → 20.13 | 22.01 → 20.42 |
| Windows | 4,742 → 5,011 | +5.7% | 53.38 → 50.46 | 58.24 → 54.69 | 62.29 → 57.55 |

Both arms independently recovered the same state and retained equal database sizes (3,751,936 B per arm on both platforms). The 40 group acknowledgments per sample make tail percentiles coarse; they remain group-level measurements, not per-action or API latency. The separate quality run [46984410096](https://github.com/111ignore6/marketworld/actions/runs/46984410096) passed on Windows and Ubuntu.

### V11 million-action V10-to-V11 migration certification

The hosted [migration certification run 46993967609](https://github.com/111ignore6/marketworld/actions/runs/46993967609) completed on Ubuntu with Python 3.12.16 and SQLite 3.46.1 at commit f995a373eada710bb7739f994cc091153ca37599. Its deterministic synthetic source contains 500,000 matched pairs, 1,000,000 durable actions and 500,000 fills. The workflow generated a V8 baseline, built a fully sealed Zstandard/hashless-v2 V10 file, copied and rewrote it to V11, then independently recovered V11 against the V8 state.

| Representation | Complete file-family bytes |
|---|---:|
| V8 source | 331,911,168 |
| Full-prefix hashless V10 | 83,148,800 |
| Migrated V11 | 63,373,312 |

The migrated V11 file occupies 19.09% of the V8 source family, a measured **80.91% reduction**. It is 3,008,921 B below the 20% ceiling of 66,382,233 B. The final V11 file is 19,775,488 B smaller than the matched full-prefix V10 copy. Locator rewrite plus VACUUM reclaimed 39,219,200 B from the larger transient staged file before VACUUM; that transient size is relevant to peak-disk planning and is included in the workspace sample. The V8 family count includes its 32,768-byte SHM file; the V10 and V11 families each contain only the main database after close. This is a full-prefix, synthetic migration result, not a general production ratio.

Exact state and metadata matched, independent V11 recovery verified, and the V10 source file's SHA-256 remained unchanged. V10 remains available for rollback. The V11 output requires a newly issued external anchor because the schema-10 anchor does not cover the migrated file. The initial Linux stage RSS was 460,451,840 B; 100 ms workspace sampling observed 581,173,377 B peak. The generated V8 writer completed 1,000,000 actions at 9,602 actions/s; this does not measure the online V11 writer. The later Windows/Linux matrix [46997582132](https://github.com/111ignore6/marketworld/actions/runs/46997582132) passed with identical V8/V10/V11 file-family sizes and exact recovery on both platforms. Windows maximum stage RSS was 417,435,648 B; sampled workspace peak was 581,173,377 B. The 90% / 100% sealing and VACUUM matrix and million-action online writer remain open.

### V11 online locator and native-kernel hosted comparison

The dual-platform [native V10 run 46993967504](https://github.com/111ignore6/marketworld/actions/runs/46993967504) also exercised online V10/V11 sealing with three alternating 10,000-action samples per OS. Both arms recovered identical state. V10 used 3,444,736 B and V11 3,428,352 B (-0.48%) on both platforms. Median online seal time changed by -0.8% on Windows and -1.3% on Linux; recovery changed by +1.4% on Windows and +0.7% on Linux. This confirms cross-platform correctness and near-neutral small-workload timings, not a meaningful online storage or speed improvement.

On the same workflow, the optional Rust block/locator kernel passed exact raw-row and recovered-state checks. For a 128-row block size, a 128-probe locator run took 22.5 ms versus 115.5 ms on Windows and 16.3 ms versus 97.5 ms on Linux; full recovery took 303.8 versus 515.9 ms on Windows and 269.4 versus 452.3 ms on Linux. Across 128, 256 and 1,024-row blocks, point probes improved roughly 5.1–7.5× and full recovery 1.6–1.7× in this 12,000-action sample. Larger blocks reduced file size but increased point-lookup time. The Rust path remains optional until a larger mixed workload, install/package cost, RSS and end-to-end API effects are measured.

The paired three-cycle engine_gate still failed strict write and lifecycle gates: V10 retained 1,679,360 B versus 2,273,280 B for V8 (-26.1%), while median V10 write throughput fell by 4–23% depending on platform and durability policy. Recovery was approximately even. A separate 8,000-action canonical-seal comparison measured a 5.3% Windows and 6.6% Linux throughput gain for the fused writer, with seal time down 9.0% / 9.9%, recovery down 6.5% / 7.3%, equal file size and exact recovered state. Keep these scoped to their benchmark arms; they do not erase the broader V10 lifecycle gate failure.

### Million-row packed locator component comparison

The dual-platform run [46998693336](https://github.com/111ignore6/marketworld/actions/runs/46998693336) built and compared a deterministic 1,000,000-row locator with 3,000 probes, then ran a separate 20,000-action V10 profile. The packed locator encoded to 9,262,170 B. The synthetic SQLite candidate database measured 35,328,000 B on both systems; its schema includes `run_id` and an ordinary rowid, unlike the V11 `WITHOUT ROWID` table. The comparable V11 locator page size from the migration report was 17,063,936 B, making the raw packed payload 45.7% smaller by this indicative component comparison. This does not include V12 metadata, a whole database migration, WAL/journal peaks or durable append costs.

Warm 3,000-probe medians were 11.605 ms packed vs 11.783 ms SQLite on Ubuntu and 7.272 ms vs 13.969 ms on Windows; peak RSS was 40,292,352 B and 38,195,200 B respectively. On the separate 20,000-action profile, packed lookups were slower: 15.049 ms vs 7.380 ms on Ubuntu and 9.080 ms vs 5.922 ms on Windows. The component data supports testing an adaptive threshold for large sealed histories and rejects small-run promotion without further end-to-end evidence.

The same run's 128,000-row segmented encoder reduced cumulative logical encoder output by 79.5% and ran 3.15x faster on Linux and 3.90x faster on Windows. These measurements exclude physical rewrite and journal I/O; they do not claim equivalent disk-write savings.

The end-to-end V10-to-V12 certification [47003641250](https://github.com/111ignore6/marketworld/actions/runs/47003641250) passed on Ubuntu and Windows with one deterministic source containing 1,000,000 actions and 500,000 fills. The complete SQLite file-family measurements were:

| Representation | Ubuntu bytes | Windows bytes | Reduction vs V8 |
|---|---:|---:|---:|
| V8 source | 331,911,168 | 331,911,168 | — |
| Fully sealed V10 | 83,144,704 | 83,161,088 | 74.95% |
| Migrated V11 | 63,369,216 | 63,385,600 | 80.90% |
| Packed V12 | 55,574,528 | 55,590,912 | 83.25% |

V12 saved 7,794,688 B (12.30%) relative to V11 and 27,570,176 B relative to fully sealed V10. Its packed locator payload is 9,262,170 B. Both platforms passed exact evidence, independent recovered-state, unchanged-source, V11/V12 80% size and <1 GB sampled workspace gates. Sampled workspace peaks were 599,087,209 B on Ubuntu and 606,855,041 B on Windows; maximum stage RSS was 459,341,824 B and 417,271,808 B. V11 recovery took 104.37/109.57 s and V12 took 106.45/109.10 s (Ubuntu/Windows), showing no consistent recovery speedup. This certifies an offline full-prefix migration candidate; it does not certify million-action online writing, append, or crash recovery. V12 remains read-only.

The follow-up [dual-platform anchor certification 47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063) passed with one million actions and 500,000 fills. Fresh V11 and V12 HMAC/MMR snapshot creation and full audit both matched the V8 source on Ubuntu and Windows, each covering 1,000,007 sequences and 977 sealed blocks. Anchor-stage times were 157.06/169.25 s on Ubuntu and 207.27/210.37 s on Windows (V11/V12); stage peak RSS was 272,445,440/299,974,656 B on Ubuntu and 260,472,832/282,955,776 B on Windows. The ephemeral key/token files were deleted before artifact upload. Reports contain no secret bytes. This confirms snapshot authenticity at this scale; it does not establish later immutability, online million-action writing, or V12 append/crash recovery.

A separate one-shot Windows probe applied Zstandard to the raw 1,000,000-row packed locator and required an exact decompression round trip. Levels 1–9 saved only 0.70–0.77% of the locator bytes; level 19 saved 2.60% (about 241 KB, or 0.43% of the complete V12 file). The measured level-19 encode took 1.23 s versus 0.020 s at level 3, with 0.014 s versus 0.0024 s to decode. This synthetic component probe omits SQLite and full recovery; the small whole-file saving does not justify adding compressed-locator format and memory complexity, so it is rejected.

A bounded 20,000-action/79-block exploratory probe compared Zstandard levels, trained dictionaries and standard-library/available alternative codecs over the actual decoded timeline and trade block payloads, with exact round trips. It ran locally on Windows 10 (19045), Python 3.13.0, SQLite 3.51.1 and Zstandard 0.25.0, on the i5-13500H; source code was commit `3e5fe7d929a19d3772101e4f509191f4147a5fae`, with no CI run. The sample used 10,000 matched pairs, short identifiers, a full-prefix V10 candidate, 256-row blocks and Zstandard level 3 as baseline. One shared 8 KiB Zstandard dictionary saved 0.56% net after storing the dictionary; 16–64 KiB dictionaries increased total payload-plus-dictionary bytes. Zstandard level 19 saved 2.62% payload bytes at 53× the level-3 encode time. LZMA level 6 saved 3.91% at 125× encode time and 16.6× decode time; Brotli quality 11 saved 7.18% at 287× encode time and 2.8× decode time. These are small component-only timings, not full SQLite file-family or million-action results. The gains do not justify new codec metadata, dependencies and long-run CPU cost; retain Zstandard level 3 as the current default and revisit only with a larger whole-file benefit.

The million-action artifacts were produced at commit `6af87a1` and record external-anchor support as false. The dual-platform follow-up [47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063) now fully audits V11/V12 snapshot anchors against matching V8 evidence. It writes ephemeral key/token files in a unique temporary directory outside the databases, reads them back for audit and removes them before artifact upload. Reports contain only version, range, block count, token length and verification booleans; no key or token bytes. Incremental extension/suffix sync now supports schemas 9/10/11, with V11 runless-locator sync, sealing, token retry and full-audit regression passing locally; V12 remains read-only. The updated targeted anchor/migration set passes 29 tests; full local quality passes 594 tests with 28 dependency skips, Ruff, and Mypy.

### High-entropy identifier scale gate and range block v3 (2026-12-03)

The one-million-action long-ID migration matrix [47009950515](https://github.com/111ignore6/marketworld/actions/runs/47009950515) completed on Windows and Ubuntu with exact V11/V12 independent recovery and external-anchor audits, but failed both 80% storage gates. The complete file-family sizes matched across platforms: V8 590,925,824 B, fully sealed V10 158,588,928 B (73.16% reduction), migrated V11 138,878,976 B (76.50%), and packed V12 131,084,288 B (77.82%). V12 exceeded the 20%-of-V8 ceiling by about 12.9 MB. This confirms that the short-ID 80.90%/83.25% offline results did not cover the high-entropy ID workload.

The follow-up adds opt-in sealed-range version 3. It encodes strict 128-character lowercase/uppercase hex strings as the exact 64 decoded bytes, preserves original case, and leaves other strings in the existing UTF-8 representation. Column encoding also replaces per-ID tags with a compact presence/case map. V1/v2 payloads remain unchanged; v3 uses a distinct digest domain and requires the existing hashless chain reconstruction. Local long-ID builder, prepared seal, online seal, and independent recovery checks pass, including a 500-pair Windows end-to-end V10→V12 migration smoke using Zstandard level 19; all source and anchor audits passed. This small run is correctness evidence only.

The subsequent long-ID million-action v3 offline matrix [47023297536](https://github.com/111ignore6/marketworld/actions/runs/47023297536) measured the complete retained file family as V8 590,958,592 B, V10 142,790,656 B (75.84% reduction), V11 123,142,144 B (79.16%), and V12 115,347,456 B (80.48%) on Ubuntu; Windows sizes differed by only 8,192 B. Exact independent recovery and unchanged-source checks passed. V12 cleared the 80% limit by about 2.84 MB; V11 missed by about 4.95 MB, so the workflow correctly failed its V11 storage gate. V12 is still read-only and the test built/migrated offline; this does not certify online writes, append, crash recovery, or V10's 80% target. Level 19 has a substantial encoding CPU cost and remains scoped to the explicit storage probe. See `storage-next-format-v3.md`.

To address the remaining online storage gap, the branch adds experimental schema 13 with an appendable binary-carry packed locator in the same SQLite transaction as range sealing. Small-scale direct construction, collision, append, seal, anchor, and recovery tests pass; no million-scale V13 size, write-amplification, or latency result is available yet. The hosted V10/V11/V13 matrix is the acceptance evidence. The earlier local 11.9% smaller screen used only 4,000 durable actions. A later 100,000-action `run_slot` normalization screen saved 11.87% relative to V10, but the complete candidate was only 79.28% smaller than V8 and remained 484,967 B above the 80% size ceiling; it did not run the online candidate lifecycle. Neither local screen establishes the million-action target; see [`storage-lab-succinct-locator.md`](storage-lab-succinct-locator.md).

A standalone exact-shape encoder prototype attempted to remove dynamic allowed-field set construction for common submit/cancel payloads. Seven alternating rounds of 30,000 prebuilt payloads measured 0.078360 s for the existing encoder and 0.085006 s for the candidate median (+8.5% time); representative encoded bytes matched. This microbenchmark did not include the engine path, the candidate was rejected, and no production code changed.

### Online full-prefix storage screen (2026-12-03)

The Linux long-ID leg of the online V10/V11 certification run
[47030747902](https://github.com/111ignore6/marketworld/actions/runs/47030747902)
used 500,000 matched pairs (1,000,000 durable actions, 500,000 fills), four
instruments, range block v3, Zstandard level 19, FULL/DELETE durability, and
256-action GroupWriter batches. The independently generated V8 source was
590,925,824 B. The final online file families were V10 142,786,560 B
(75.84% smaller) and V11 124,801,024 B (78.88% smaller); the 80% ceiling was
118,185,164 B, so both storage gates failed. Full V8 state recovery, exact
evidence/head comparison, and source-byte retention passed for both arms.

Online writes completed at 7,559.8 actions/s for V10 and 7,704.1 actions/s for
V11, versus 1,118.5 actions/s for the serial V8 writer on this hosted runner.
The storage candidates used batch commits while V8 used per-action commits, so
this is evidence for the full batching path at equal FULL/DELETE durability,
not an isolated locator or engine-kernel speedup. Online sealing took 179.5 s
and 176.6 s across two audited phases; independent recovery took 50.6 s and
51.6 s. Peak stage RSS was 2,139,529,216 B for V8 generation, 1,558,388,736 B
for V10, and 1,568,034,816 B for V11, corresponding to about 27.2% and 26.7%
lower candidate-stage peaks. This does not meet the 30% memory target. The
sampled logical workspace peak was 1,121,012,943 B, above the 1,000,000,000 B
gate; it is a file-length sample and should not be read as RSS or allocated
disk. The job passed lint and 80 focused tests, then failed only the V10/V11
80% size gates and workspace gate. V13 was not in this commit's run. This is a
matched-pair storage screen; mixed workloads, request-tail latency, and an
equivalent V8 recovery measurement remain open.

### Windows GroupWriter CPU profile (2026-12-03)

A one-repeat cProfile wrapped the existing 10,000-action mixed
`group_persistence_compare` workload on the Windows i5-13500H (12 cores / 16
threads, 15.73 GiB physical RAM; 1.6 GiB free at the time). The workload used
FULL/DELETE and groups of at most 256. cProfile recorded 28.25 s and 28.96
million calls across comparison, SQL-diagnostic and recovery stages;
instrumentation makes these function totals unsuitable as production timings.
The largest cumulative paths included `GroupWriter.commit` (160 calls, 21.35
s), `SQLiteStore._idempotent` (40,000 calls, 8.88 s),
`_HybridWriteStore._flush_group_actions` (160 calls, 10.76 s), and
`SQLiteStore.record_action` (40,000 calls, 5.03 s). `sqlite3.Connection.execute`
accounted for 9.35 s internal time across 22,702 calls. `_encode_action_payload`
accounted for 0.38 s internal time across 40,000 calls, about 1.3% of profiled
wall time. These timings overlap by call hierarchy. The benchmark's unprofiled
single repeat measured bulk/single write at 1.824/1.854 s, or 5,481/5,393
actions/s; the 1.6% throughput difference is too small for a stable claim.
This profile places JSON payload encoding below SQL and per-action admission on
this workload, so replacing it wholesale has a small Amdahl ceiling. Next work
should measure and reduce database VM calls and transaction-local admission
costs, then re-profile before adding a batch encoder. This sample is not an
HTTP latency or million-action result.

### Compact locator fingerprint and range V5 screen (2026-12-03)

A local Windows long-ID run used 10,000 durable actions, 5,000 fills,
FULL/DELETE, 256-action groups and Zstandard level 19. The deterministic V8
reference was 6,782,976 B. V10 was 1,638,400 B (75.85% smaller), V11 was
1,466,368 B (78.38%), and V13 with the new 32-bit packed locator was
1,351,680 B (80.07%). Every arm passed exact raw-evidence comparison,
independent V8 state recovery and source-byte retention. V13's locator payload
fell from 93,033 B to 53,033 B versus the same V5 range encoding with the
64-bit locator; its complete file fell by 36,864 B after SQLite page rounding.
The V13 writer and recovery completed in 3.73 s and 1.02 s in this single run;
these values are not a controlled latency comparison. The run is a small
screen; million-action cross-platform certification and mixed-workload query
tails remain open.

### SQLite object-page attribution in online certification (2026-12-04)

Commit `6658aca` adds `storage_diagnostics` to the online V8/V14/V16 certification
report after each independent-recovery timer has stopped. It records complete
file-family bytes, SQLite page count/size, freelist pages, and per-table/index
`dbstat` page bytes. The workload summary carries these diagnostics into its
JSON artifact. A platform SQLite build without `dbstat` emits an explicit null;
the report does not infer object sizes. The focused Windows/Linux 100k rerun of
the weakest resting/long-ID/Zstd5 cell is [run 47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245).

A local Windows smoke used 5,000 resting actions, long IDs, Zstd 5 and
FULL/DELETE on Python 3.13.0 / SQLite 3.51.1. V8 was 3,215,360 B; V14 was
1,110,016 B (65.48% smaller) and V16 was 1,134,592 B (64.71% smaller). Exact
raw evidence and independent recovered state matched. V8's `timeline` plus its
index occupied 2,805,760 B. Each candidate used 638,976 B for `sealed_blocks`
and 372,736 B for checkpoints; V14 locator segments used 45,056 B and V16's
runless fingerprint table used 73,728 B. Recovery was 0.573/0.525 s and maximum
stage RSS was 139,964,416 B. This one 5k run validates instrumentation only;
its 65% size reductions and sub-second recovery do not predict the 100k or
million scale. See the [focused attribution report](storage-attribution-focus-2026-12-04.md)
and existing [100k checkpoint and block analysis](storage-next.md).

### Cross-platform 100k and checkpoint-history lab (2026-12-04)

The cross-platform focused run [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245)
completed on `c702f9f`. For 100k resting actions, long IDs, Zstd 5 and
DELETE/FULL, V8's file family was 72,265,728 B. V14 retained 30,097,408 B
(58.35% smaller) and V16 retained 30,957,568 B (57.16% smaller) on both
platforms. Independent recovery was 8.002/7.376 s on Linux and 14.250/13.063 s
on Windows. Linux `dbstat` attributed V14's 16,224,256 B to checkpoints,
13,242,368 B to sealed blocks and 544,768 B to Locator segments; Windows
explicitly reports no `dbstat` data. This is far from the 80% file-family goal.

An isolated 10k Windows experiment omitted historical `seen_order_ids` from
V14 checkpoints and reconstructed the set from the fully verified history.
File size fell from 2,412,544 B to 1,921,024 B (20.37% within V14; the reduction
vs V8 improved from 63.39% to 70.85%). Write wall time increased 7.2%, while
independent restore was 0.6% slower in this single pair. No 100k or million
conclusion, cross-platform lifecycle result or format promotion follows from
this sample. The default codec remains unchanged; see the
[attribution report](storage-attribution-focus-2026-12-04.md).

### Repeated checkpoint-history candidate and Zstandard levels (2026-12-04)

Two focused cross-platform 100k runs, [47344175272](https://github.com/111ignore6/marketworld/actions/runs/47344175272) and [47346416571](https://github.com/111ignore6/marketworld/actions/runs/47346416571), compared default V14/V16 with the isolated `lab-reservation-history-v1` V14 checkpoint layout on `resting / long-ID / Zstd5 / DELETE-FULL`. The same V8 source head and state fingerprint were used. Candidate V14 retained **18,550,784 B** on both platforms versus **30,097,408 B** for default V14, a 38.36% reduction within V14 but only 74.33% versus the **72,265,728 B** V8 family. It remains **4,097,639 B** above the 80% ceiling. The candidate's two runs passed full candidate-chain checks, semantic evidence comparison, exact independent V8 state recovery, and source immutability. Raw evidence hash equality is expected to be false for the V14 candidate because its checkpoint marker and derived chain hashes change; it is not reported as raw-equal. V16 remains 30,957,568 B and unchanged.

All four cross-platform focused reports and their metric/evidence fields are retained in [checkpoint-history-focused-2026-12-04.json](checkpoint-history-focused-2026-12-04.json); it contains synthetic-workload hashes and aggregates only, without source database, event payload or credentials.

On Linux, candidate V14 checkpoint pages fell from 16,224,256 B to 4,689,920 B; `sealed_blocks` stayed 13,242,368 B and 8-way Locator segments stayed 544,768 B. Thus most remaining bytes now sit in event blocks. Windows `dbstat` is unavailable and reported null rather than inferred. Candidate workspace stayed around 142 MB on Linux and 124–128 MB on Windows; maximum process RSS for the whole run, which includes V8 source generation, was about 535 MB and 2.07 GB. That top-level RSS cannot be attributed to the checkpoint candidate.

The reverse-order default comparison [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576) completed successfully on both platforms. Linux second-run V14 write/seal/recovery was 10.02/13.92/6.77 s and Windows was 26.78/27.77/13.51 s, compared with 16.48/20.19/9.59 s and 16.36/21.08/10.61 s in the first default sample. Unchanged V16 also varied materially between runs (Linux write 16.79 to 7.77 s; Windows 14.28 to 21.62 s). Candidate V14 timings varied between repeats and platforms. The spread shows hosted-runner noise; do not infer a stable performance regression or improvement from these four cells.

A separate local, five-repeat Zstandard lifecycle comparison is recorded in [the raw summary](zstd-lifecycle-long-100k-2026-12-04.json). It uses 100k durable matched actions (50k fills), long IDs, V14 8-way, RangeBlock V5, Windows 10, Python 3.12, DELETE/FULL, and the same V8 source for all levels. Median file family / full seal-and-recovery / seal / recovery values were:

| Level | File family | Seal + recovery | Seal | Recovery | Process peak RSS | Experiment workspace |
|---|---:|---:|---:|---:|---:|---:|
| Zstd 3 | 12,988,416 B | 21.38 s | 11.12 s | 10.22 s | 107,315,200 B | 79,929,548 B |
| Zstd 5 | 12,800,000 B | 21.39 s | 11.17 s | 10.21 s | 107,151,360 B | 79,741,132 B |
| Zstd 9 | 12,673,024 B | 21.83 s | 11.62 s | 10.21 s | 106,655,744 B | 79,614,156 B |
| Zstd 19 | 12,673,024 B | 29.06 s | 18.74 s | 10.32 s | 107,421,696 B | 79,614,156 B |

In this one-platform matched workload, Zstd 5 yields a 1.0% larger family than Zstd 19 with roughly 26% lower full seal-and-recovery wall time; it also clears 80% reduction against that run's 66,940,928 B V8 family. The data supports Zstd 5 as a promising online level for this measured workload, not as a universal choice: it does not cover resting, cancel, multi, mixed, Linux or Windows, and does not replace the full candidate matrix.

### HTTP request observation overhead (2026-12-06)

The three-arm loopback experiment [run #47657823208](https://github.com/111ignore6/marketworld/actions/runs/47657823208) measured source `e722c497f24dd4ec0fb0833692b077c980846f9c`; marker commit `da396424d2c797de88127a50a7bd13e437800e49` routed that source into the run. One Ubuntu hosted runner sent sequential HTTP/1.1 keep-alive `GET /api/v1/protocol` requests to a fresh worker for each arm. The endpoint is read-only, does not use participant authentication or observation work, and does not touch a database. The three arms were observation off, synchronous JSONL writes, and batched JSONL writes. Three cyclic, position-balanced paired blocks each used 20 warmup and 500 measured requests per arm. All paired response bodies matched; all measured statuses were 200. Every observation-enabled arm wrote its expected 500 records with zero drops, and flush and graceful shutdown gates passed.

| Arm | Median throughput (req/s) | P50 (ms) | P95 (ms) | P99 (ms) |
|---|---:|---:|---:|---:|
| Off | 1820.16 | 0.540 | 0.583 | 0.676 |
| Synchronous | 1035.94 | 0.965 | 1.080 | 1.146 |
| Batched | 1436.91 | 0.666 | 0.879 | 0.915 |

Paired-block throughput differences were +38.48% for batched versus synchronous, -22.89% for batched versus off, and -43.09% for synchronous versus off. Thus batching reduced the observed cost relative to synchronous writes in this setup, while still costing throughput relative to disabling observation. Each request percentile is calculated within one run from 500 samples; P99 is marked `insufficient_tail_samples`. The independent unit for arm comparisons is the paired block, and there are only three blocks. CPU is the process CPU-time delta across the request window divided by that window's wall time. RSS peak is sampled every 250 ms and may miss short-lived peaks. A hard kill can lose observations still waiting in the batch queue. This is an exploratory result for one runner and a sequential loopback read-only route; it does not estimate remote, concurrent, authenticated, transaction, or general API performance, and does not establish production overhead or a stable ranking.

### 真实 V10 参赛请求三臂实验（2026-12-06）

GitHub Actions [run #47678360274](https://github.com/111ignore6/marketworld/actions/runs/47678360274) measured source `ca963056d117b186ca8296211668a5c84789ae42` (marker/head `6de397c4d1e69660db632596a341373cd050514a`). The Windows `trading-windows` job succeeded and its JSON artifact independently verifies 3 paired blocks × 3 arms, 100 measured cycles per arm per block, and 100 observations, order submissions, and cancellations per run. Responses matched within all blocks. Independent V10 recovery, hash chain, DELETE/FULL durability, ledger/state/evidence fingerprints, zero residual orders/reservations/positions, zero trades, observation flush/drop and Windows resource gates passed. The Linux job's resource gate reported available RAM unknown, although free disk was about 93.14 GB; the reported failure was a missing v2 ancestor memory limit, so the run does not establish that the runner actually lacked memory. Linux skipped installation and measurement; the **workflow conclusion is failure**, and this is not a cross-platform result.

| Block | Order and elapsed time (s) | Throughput (off / synchronous / batched, req/s) |
|---|---|---|
| 01 | synchronous 6.132 → off **45.182** → batched 6.625 | 6.640 / 48.924 / 45.284 |
| 02 | off 6.031 → batched 6.411 → synchronous 6.487 | 49.744 / 46.244 / 46.796 |
| 03 | batched 6.383 → synchronous 6.095 → off 6.305 | 47.584 / 49.221 / 46.996 |

The first off arm is a marked 45.182-second outlier against 6.031 and 6.305 seconds in the other blocks; its order/cancel arrays contain long stalls. Preserve it in the record and do not use three-block medians to rank arms. Each operation has only 100 observations per run, so all P99 values are `insufficient_tail_samples`; the three blocks are also too few for a stable comparison. Artifact review found no request bodies, credentials, order IDs, ledger details or databases; `report.json` has `request_path: null`. The nine `run.json` files expose absolute `server_log` path metadata and `identity.python_executable` exposes an absolute Python executable path, although no log files were uploaded. The artifact expires after seven days. Full methodology and evidence limits are recorded in [the HTTP request observation benchmark note](http-request-observations-benchmark.md#首次真实-v10-三臂实验windows-成功workflow-失败2026-12-06). This single Windows hosted-runner result does not certify Linux, remote or concurrent traffic, matching workloads, cross-platform performance or million-scale execution.
