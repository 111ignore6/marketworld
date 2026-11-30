# Iteration report — checkpoint recovery benchmark

Date: 2026-12-01  
Repository: `111ignore6/marketworld`  
Branch: `work/clean-foundation`  
Code/test commit: `73cf356e97d2d7de3d541a0ebaf1b5f196040cdc`

## Delivered

1. Added `marketworld-checkpoint-benchmark` and `python -m marketworld.benchmarks.checkpoints`.
2. The benchmark creates a deterministic matched-order run, checkpoints halfway through, then copies the closed SQLite database.
3. One copy retains the valid checkpoint. In the other copy, only the checkpoint blob is deliberately corrupted, forcing verified full replay against the exact same timeline evidence.
4. Both recovery paths must produce exactly equal exported run state. The benchmark also checks actual replayed action counts rather than inferring replay savings from elapsed time.
5. Reports checkpoint creation time, compressed/uncompressed bytes, compression ratio, SQLite page growth, hash-chain verification time, total recovery time, replayed action count and Python-traced peak allocations.
6. SQLite WAL is truncated before and after measuring checkpoint storage growth. This avoids under-reporting growth when a preallocated WAL file already has sufficient capacity.
7. Added a unit test for exact state equivalence, expected replay counts, workspace safety and storage telemetry.
8. Extended the performance GitHub Actions workflow to run both 1,000-pair and 5,000-pair checkpoint profiles and upload the JSON reports.
9. Added transactional retention of the two newest checkpoint blobs. Older blobs are deleted in the same transaction as a new checkpoint, while every `checkpoint_created` timeline marker remains. Recovery tries the newest retained snapshot first, then the previous valid one, and only then falls back to full replay.\n10. Added `marketworld optimize-db`, an offline maintenance command that refreshes SQLite planner statistics and runs incremental vacuum without reconstructing every experiment run.

## CI certification

- Quality workflow #345: passed.
- Ruff: passed.
- Mypy: passed.
- Pytest: **143 passed, 1 warning**.
- Performance workflow #135: passed; both 1k and 5k checkpoint profiles completed and uploaded artifacts.
- Environment: GitHub-hosted Ubuntu, Python 3.12.16, SQLite 3.46.1, 2 vCPUs.

The single warning is the existing Starlette deprecation warning for its `httpx` TestClient integration; it does not affect the test result.

## Measured results

Two CI samples were collected for each workload (runs [#108](https://github.com/111ignore6/marketworld/actions/runs/46468957972) and [#109](https://github.com/111ignore6/marketworld/actions/runs/46468994846)).

| Workload | Mean checkpoint recovery | Mean full replay | Mean startup reduction |
|---|---:|---:|---:|
| 1,000 matched pairs / 2,000 actions | 0.634 s | 0.863 s | 26.5% |
| 5,000 matched pairs / 10,000 actions | 3.436 s | 4.822 s | 28.8% |

At each workload size, checkpoint recovery replayed half as many simulation actions. All four comparisons returned exactly equal exported run state.

| Checkpoint metric | 500-pair prefix | 2,500-pair prefix |
|---|---:|---:|
| Creation time | 25.5–33.5 ms | 122.9–208.5 ms |
| Uncompressed state | 211,567 B | 1,054,076 B |
| Compressed blob | 6,797–6,800 B | 29,235–29,236 B |
| Compression ratio | 31.1× | 36.1× |
| Allocated SQLite page growth | 8,192 B | 28,672 B |

## Findings and interpretation

### 1. Checkpointing is beneficial, but it does not halve startup time

The action replay count fell by 50%, while end-to-end recovery time fell by approximately 26–29%. Both paths still perform complete hash-chain verification. The checkpoint path additionally validates the prefix timeline's registration, scenario, lifecycle and action envelopes.

Hash-chain verification alone took approximately 0.115–0.141 s at 2,000 actions and 0.586–0.756 s at 10,000 actions in these runs. Prefix validation is another linear pass. These costs explain why the startup gain is smaller than the action replay reduction.

### 2. Snapshot storage is compact for this workload

The accounting journal is included in the uncompressed snapshot, but compresses well because its structured records are repetitive. At the measured sizes, the checkpoint added 8 KB or 28 KB of SQLite page allocation. This is encouraging, but the workload has only one instrument and two participants; it is not a general storage guarantee.

### 3. Restore has a higher memory peak

Checkpoint recovery peaked at approximately 2.11 MB versus 1.40 MB for full replay at 2,000 actions, and 7.52 MB versus 5.22 MB at 10,000 actions. Decompression and reconstruction temporarily add allocations while the restored market and accounting journal are built.

### 4. No automatic cadence should be chosen yet

Two samples on shared CI hardware are enough to establish that the benchmark works and that checkpoint recovery helps this workload. They are not enough to choose a universal checkpoint interval. More repetitions, realistic resting-book/cancellation/scenario workloads, and Windows target-machine measurements are still required.

## Remaining limitations

- Checkpoints are still manually triggered; automatic cadence is not implemented.
- Old checkpoint blobs are not yet pruned. Timeline checkpoint markers remain part of the evidence chain.
- Each checkpoint serializes the full accounting journal.
- Recovery still verifies the full hash chain and scans the checkpoint prefix.
- The profile workload is a synthetic, fully matched, single-instrument market; it does not yet cover resting-book-heavy, cancellation-heavy, multi-instrument or scenario-heavy runs.
- No Windows local validation was performed in this iteration.

## Recommended next slice

Implement **checkpoint blob retention and cleanup** first. The current recovery path only loads the newest checkpoint; older blobs therefore consume storage without providing fallback recovery. Keep the timeline markers for audit, prune obsolete blobs transactionally, and test that recovery remains correct after pruning and that corruption of the newest retained blob safely falls back to full replay.

After retention is certified, add an explicit checkpoint cadence policy based on measured event volume, then optimize restore memory and the linear prefix/hash verification paths without weakening evidence integrity.
