# V10 Uvicorn group-commit candidate benchmark

`marketworld.benchmarks.uvicorn_admission_compare` is an opt-in real-TCP
candidate comparison. It starts one Uvicorn process per sample and sends
concurrent HTTP/1.1 submit/cancel requests over loopback. It does not change the
V10 default (`group_size=32`, `wait_seconds=0`), the writer path, or SQLite
DELETE/FULL durability.

The three arms use the same initialized database bytes and deterministic
one-participant, noncrossing buy/cancel action set:

| Arm | Group size | Wait |
| --- | ---: | ---: |
| `single` | 1 | 0 ms |
| `greedy` | 32 | 0 ms |
| `grouped` | 32 | 1 ms |

Each repeat rotates the arm order. Each synthetic order has a unique
idempotency key; submit and cancel remain sequential within that pair while
different pairs run concurrently. The workload intentionally avoids fills and
cross-pair dependencies, so it can compare final semantics while arrival and
timeline order differ. It does not establish correctness for competing orders,
fills, or other order-sensitive workloads. The runner retains a per-key
receipt/sequence evidence digest and does not claim equal timeline hashes.
For every action key, it normalizes the public HTTP receipt against the
timeline identity columns and persisted optional receipt fields, then requires
exact equality. It uses SQLiteStore's existing decoder for both canonical JSON
receipts and the compact revision-only BLOB receipt used by V10 submit actions.
Only the storage representation differs: nullable fields omitted from
`response_json` normalize to the HTTP `null` value, while trade details come
from `action_trades` (which this noncrossing workload requires to be empty).
Each action's sequence, predecessor hash, and event hash remain in the evidence
digest; different arrival order is reported rather than hidden.

The admission status now reports `group_attempts`, `group_commits`, and
`groups_by_size` alongside the existing counters. The benchmark requires these
to reconcile with accepted actions and separately requires the
`sqlite_commit_sync` stage call count to equal committed admission groups. A
failed action-group attempt cannot be silently omitted from the attempt count.
The final database must independently recover and verify its evidence chain;
final semantic state fingerprints must match between arms. Recovery runs after
the timed HTTP interval.

The baseline comparison runs without `StageProfiler`; its throughput and
latencies do not include profiler instrumentation. A separate one-sample-per-arm
diagnostic block enables `StageProfiler` to record SQLite commit calls and
sampled worker RSS/workspace. Its rate difference from the baseline median is
reported as a profiler/resource-sampling probe only, not as a stable overhead
estimate or as baseline performance. In the unprofiled timed arms,
`group_commits` counts successful `V10Gateway.action_group` transactions; the
runner verifies attempts, commits, action totals, and group-size histogram
reconcile. Only the profiled diagnostic directly cross-checks the SQLite
`sqlite_commit_sync` call count against committed groups.

The report includes balanced sample order, per-arm wall throughput and latency
quantiles, group histogram, direct SQLite commit count in diagnostic arms,
final file-family bytes, sampled worker RSS/workspace, per-key receipt digest,
timeline sequence-evidence digest, and independent recovery status. The
successful output retains only the JSON report, `arm-result.json` summaries,
and numeric-only
`profile-diagnostic/<arm>/stage-profile.json` files. It removes every arm's
SQLite file family and server log. On failure it also removes the DB family,
log, and profile file, retaining a small `arm-failure.json` with stage and
exception type only. Cleanup operates only on known files directly within the
benchmark-created arm directory. RSS/workspace are sampled at a bounded
interval, so their peaks are lower bounds. Diagnostic sampling is isolated from
baseline performance results.

Before the timed interval, the runner makes two health/status request pairs and
prestarts all executor threads behind a barrier. It does not execute a mutating
warm-up action, so the first measured submit still includes cold action-path
work. Each synthetic pair reuses one HTTP/1.1 connection for its submit and
cancel; connection setup is included in submit latency and total throughput.
Executor creation and shutdown are outside the timed interval.

Run only on a host with enough free memory and disk for the selected sample:

```powershell
python -m marketworld.benchmarks.uvicorn_admission_compare `
  --workdir D:\mw-results\uvicorn-admission `
  --pairs 500 --workers 8 --repeats 3
```

Output directory must be new or empty. The full CI suite discovers a separate
`integration` smoke using this runner (`pairs=2`, `workers=2`, `repeats=3`). It
requires at least 4 GiB of verified available RAM and 5 GiB of verified free
disk, matching the project's existing real-transaction integration gate. On
ordinary quality CI, unknown or insufficient resources produce an explicit
pytest skip; the run summary must distinguish a passed smoke from a skipped
one. A dedicated required smoke invocation sets
`MARKETWORLD_UVICORN_SMOKE_REQUIRED=1`, which turns the same resource result
into a hard failure. Dedicated cross-platform resource-gate wiring remains
separate from ordinary quality CI. Local unit tests cover arm balance, counter
reconciliation, sanitized profiler output, receipt comparison, failure
cleanup, and preflight bounds. The full default workload has not yet been run;
the smoke is only a lifecycle and correctness gate. Its results are candidate
evidence, and any failed arm must remain a failure rather than being dropped.
