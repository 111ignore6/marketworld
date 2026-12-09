# Iteration report — automatic checkpoint cadence

Date: 2026-12-01  
Repository: `111ignore6/marketworld`  
Branch: `work/clean-foundation`  
Implementation/test commit: `2a9b828551019b4b77901992d96fc40908201945`

## Delivered

1. Added an operational checkpoint cadence, defaulting to **1,000 durable timeline records** after the most recent `checkpoint_created` marker.
2. The cadence is configurable through `MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS`. A positive integer sets the threshold; `0`, `off`, `disabled` or `none` disables automatic snapshots. Invalid values fail explicitly. Programmatic callers can pass `checkpoint_interval_events` to `RunManager`.
3. The last checkpoint marker sequence is restored from the hash-chained timeline on startup, even if its snapshot blob has been pruned. A restart therefore continues the existing cadence rather than restarting the event counter.
4. A due checkpoint is serviced only after `advance_run` has durably committed its clock-advance transition. Participant order and cancellation requests do not trigger checkpoint serialization or compression.
5. When participant activity crosses the threshold, the checkpoint becomes due and remains pending until the next advance boundary. CLI `status` reports the configured interval, last marker, durable records since that marker, due state and any deferred serialization error. `advance-run` returns the updated checkpoint status.
6. An expected `CheckpointError` (for example, an opaque callback or an oversized snapshot) is logged and deferred; the already committed advance remains successful, the due state remains visible, and the next advance boundary retries. An uncertain SQLite write failure still follows the existing quarantine policy.
7. Updated the API and CLI runtime construction to read the same environment setting. Manual `checkpoint-run` remains available.

## Scheduling contract

The scheduler is deliberately a **synchronous safe-boundary hook**, not a background thread or a participant-request hook.

- Trigger: after a successful, durable `RunManager.advance_run` transition.
- Counter: current durable timeline head minus the latest checkpoint marker sequence (or the initial run-creation sequence when no checkpoint exists).
- Reset: successful checkpoint marker commit.
- Restart: reload the latest marker sequence from the timeline.
- Participant order/cancel paths: never serialize snapshots.
- Deferred snapshot serialization error: keep the checkpoint due and retry after a later advance.
- Storage uncertainty: quarantine; do not continue from speculative state.

This choice avoids adding another worker, lock owner, or process-lifecycle mechanism before multi-process ownership and leases are designed. The trade-off is explicit: if the threshold is crossed and no further clock advance occurs, the checkpoint remains pending.

## Configuration

Default:

```text
MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS=1000
```

Disable:

```text
MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS=0
```

The cadence is an operational recovery policy, not an economic experiment parameter. It is intentionally not written into the run's immutable market configuration; changing the setting after restart changes only when future snapshots are taken, not the recorded market semantics.

## Tests and certification

Added `tests/test_checkpoint_schedule.py` and `tests/test_settings.py`; extended `tests/test_cli.py`.

Coverage includes:

- threshold reached by participant activity, but no checkpoint is created during order submission;
- direct instrumentation that fails if participant order submission calls the snapshot encoder;
- automatic snapshot creation at the next committed advance boundary;
- exact timeline-head reset after checkpoint creation;
- restart recovery of the latest marker and continued cadence;
- disabled cadence;
- deferred serialization failure without turning a committed advance into a failed run, followed by successful retry;
- constructor and environment-setting validation;
- CLI environment configuration, advance output and status reporting.

CI environment: GitHub-hosted Ubuntu, Python 3.12.16.

- Quality workflow [#404](https://github.com/111ignore6/marketworld/actions/runs/46476073837): passed.
- Ruff: passed.
- Mypy: passed.
- Pytest: **158 passed, 1 warning**.
- Performance workflow [#167](https://github.com/111ignore6/marketworld/actions/runs/46476060268): passed; the existing deterministic 1k/5k storage and checkpoint profiles completed and artifacts were uploaded.

The single test warning is the existing Starlette deprecation warning for its `httpx` TestClient integration. The performance workflow is a regression check for the existing synthetic profiles; it does **not** yet measure the new scheduler's advance-boundary latency or process RSS.

## Remaining limitations and risks

- This is not a background scheduler. It is serviced by calls to `advance_run`; a due checkpoint can remain pending while the run is not advanced.
- The default 1,000-record threshold is an initial operational default, not a workload-certified optimum.
- The current snapshot includes the complete accounting journal. Snapshot creation and restore cost can therefore grow with run history.
- Deferred `CheckpointError` retries at each later advance boundary while still due. A future policy may need bounded retry/backoff for permanently oversized snapshots.
- No Windows target-machine validation was performed.
- No new realistic resting-book, cancellation-heavy, multi-instrument or scenario-heavy scheduler benchmark was added in this iteration.
- The branch has not been merged into `main`.

## Recommended next iteration

Measure the new scheduler before making it more elaborate:

1. Add a benchmark that separates participant action latency from advance-boundary checkpoint latency, and measures snapshot creation time, Python allocation peak and process RSS.
2. Run resting-book-heavy, cancellation-heavy, multi-instrument and scenario-heavy workloads at several history sizes.
3. Use those measurements to choose a cadence policy and determine whether a maximum snapshot-size/backoff policy is required.
4. Reduce restore memory by avoiding unnecessary simultaneous copies of decompressed state, reconstructed market structures and the accounting journal.
5. Keep full hash-chain verification and prefix evidence validation intact while profiling their cost.

Do not introduce a background worker or multi-process scheduler until the run ownership, fencing epoch and lease model is implemented.
