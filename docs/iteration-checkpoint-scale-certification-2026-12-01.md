# Checkpoint scale and recovery certification

Date: 2026-12-01  
Repository: `111ignore6/marketworld`  
Branch: `work/clean-foundation`

## Executive result

This iteration fixed a CI regression in SQLite diagnostics and revalidated the 100k-action checkpoint path. A previous profile-v5 run also completed the one-million-action matched-order workload successfully. An exact-head rerun on the post-fix commit was started and remains the final gate for this iteration.

The benchmark remains deliberately narrow: one instrument, two participants, fully matched orders. These results certify persistence and recovery at scale for that workload; they do not certify resting-book-heavy, cancellation-heavy, multi-instrument, scenario-heavy or Windows workloads, nor the 30-day / one-hour market target.

## Code correction

Commit `a350f6d20b639d212b86756faa92f0acd5a28337` fixes `SQLiteStore.database_stats()`.

SQLite can return no row for `PRAGMA mmap_size` on an in-memory database. The prior implementation indexed `fetchone()[0]` before checking for a missing row. The corrected implementation treats a missing row or NULL value as zero mapped bytes. It does not alter persistence, journal, matching, or hash-chain behavior.

The failing commit `c211f14` had Ruff and Mypy passing but two in-memory storage tests failing. The corrected branch passed:

- Ruff: passed.
- Mypy: passed.
- Pytest: **165 passed, 1 dependency warning**.
- Both push and pull-request quality workflows passed for the fix commit.

## 100,000-action current-head stress

Workflow: [long-cycle-stress #16](https://github.com/111ignore6/marketworld/actions/runs/46495628808)  
Code commit: `a350f6d20b639d212b86756faa92f0acd5a28337`  
Environment: GitHub-hosted Ubuntu, 2 vCPUs, Python 3.12.16, SQLite 3.46.1.

Workload: 50,000 matched pairs, 100,000 durable participant actions, 50,000 trades, one instrument, two participants.

| Measurement | Checkpoint recovery | Full replay |
|---|---:|---:|
| Recovery time | 59.45 s | 74.49 s |
| Simulation actions replayed | 50,000 | 100,000 |
| Process peak RSS | 100.64 MB | 99.02 MB |
| Python traced peak | 18.81 MB | 18.44 MB |
| Database files | 62.62 MB | 62.75 MB |

Checkpoint creation took 6.03 s. The compressed checkpoint was 115,561 bytes (579,843 bytes uncompressed). Both paths verified the full hash chain and produced exactly equal exported state. Checkpoint recovery was approximately 20.2% faster in this run.

The timing is higher than some earlier 100k samples and was collected while other CI workloads were active. Treat it as an observed sample, not a stable service-level guarantee.

## One-million-action profile

Workflow: [million-action-stress #2](https://github.com/111ignore6/marketworld/actions/runs/46491151367)  
Profile-v5 code commit: `3eefb7ec86031f6d0ddd45b7177b785d1f1a6e24`  
Environment: GitHub-hosted Ubuntu, 2 vCPUs, Python 3.12.16, SQLite 3.46.1.

Workload: 500,000 matched pairs, 1,000,000 durable participant actions, 500,000 trades, one instrument, two participants.

| Measurement | Checkpoint recovery | Full replay |
|---|---:|---:|
| Recovery time | 588.11 s | 733.41 s |
| Simulation actions replayed | 500,000 | 1,000,000 |
| Hash-chain verification | 94.63 s | 94.69 s |
| Process peak RSS | 422.97 MB | 409.65 MB |
| Python traced peak | 169.12 MB | 168.82 MB |
| Database files | 628.31 MB | 629.48 MB |

Checkpoint creation took 61.90 s. The compressed checkpoint was 1,143,018 bytes (6,279,856 bytes uncompressed), a 5.49x compression ratio. Both paths verified the full hash chain and produced exactly equal exported state. The checkpoint path was approximately 19.8% faster and replayed half as many simulation actions.

This run shows that the 64 MiB uncompressed checkpoint limit was not approached by this specific matched-order workload: its snapshot was about 6.28 MB. The database itself, however, grew to about 628 MB. The one-million-action result is a successful profile-v5 run on the preceding code revision. A commit comparison confirms that the only changes from `3eefb7e` to `a350f6d` are the SQLite `mmap_size` diagnostic null-row guard and test assertions; no matching, persistence, checkpoint, or recovery code changed. An exact-head rerun for commit `a350f6d` was started as workflow #3 and remains the final certification gate.

## Small and medium performance baseline

Workflow: [performance-baseline](https://github.com/111ignore6/marketworld/actions/runs/46495628826)  
Code commit: `a350f6d20b639d212b86756faa92f0acd5a28337`.

| Workload | SQLite gateway throughput | P50 action latency | P95 | P99 | Incremental DB bytes/action |
|---|---:|---:|---:|---:|---:|
| 1,000 matched pairs / 2,000 actions | 1,922 actions/s | 0.585 ms | 0.671 ms | 1.085 ms | 616.4 B |
| 5,000 matched pairs / 10,000 actions | 1,960 actions/s | 0.580 ms | 0.664 ms | 0.852 ms | 619.7 B |

These are synthetic fully matched workloads on a shared 2-vCPU runner. They are useful as a repeatable baseline, not a prediction of end-to-end agent latency.

## Interpretation and limits

1. Durable journal externalization keeps the checkpoint small: the snapshot stores current ledger state and a canonical journal digest; restore streams opening allocations and normalized trade rows to reconstruct the complete journal.
2. Checkpointing reduces simulation action replay by 50%, but total recovery improves by only about 20% because both paths still verify the entire hash chain. Hash verification alone took about 95 seconds at one million actions.
3. The one-million-action database is below 1 GB for a single run, but repeated runs accumulate. This is not proof that the complete benchmark dataset will remain below 1 GB.
4. The 423 MB recovery RSS is for one instrument and two participants. It must not be generalized to many participants, resting orders, multiple instruments or event-heavy scenarios.
5. No evidence here certifies Windows target hardware, multi-process ownership, external archive anchoring, or leaderboard valuation.

## Next engineering slice

1. Complete the exact-head one-million-action rerun on the post-fix branch.
2. Expand the checkpoint profile into deterministic workload families: resting-book-heavy, cancellation-heavy, multi-instrument, many-participant and scenario-event-heavy. Start at 10k/100k actions before scaling any family to one million.
3. Record P50/P95/P99 action latency, checkpoint creation cost, compressed/uncompressed snapshot size, process peak RSS, SQLite/WAL/SHM bytes, recovery time, and exact state equivalence for every profile.
4. Design a compact, verifiable completed-run archive and retention policy before running large evaluation cohorts. Do not delete evidence or weaken hash verification to save space.
5. After resource behavior is characterized, resume the economic-world and scenario-library work. The current backend is not yet a complete MarketWorld benchmark.

## Workflow policy

The one-million-action workflow is now manual-only. It is a long-running certification gate and should not be launched on every source-code commit. The 100k long-cycle and small performance workflows remain suitable for automatic regression checks.
