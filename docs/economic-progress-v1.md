# Typed economic worker sampled progress

A typed economic worker has an operator-only, replace-in-place JSON diagnostic
at world/economic-progress.json, plus world/economic-progress.tmp during a
write. WorkerSpec sets MARKETWORLD_TYPED_ECONOMIC_PROGRESS=1 internally;
ordinary direct CLI, matrix and extreme experiment entry points do not opt in
and their defaults are unchanged. Neither progress file appears in the artifact
manifest, download path, public market feed or entrant request/environment.

The fixed schema contains only phase, completed/planned counts, elapsed
monotonic milliseconds, sample sequence and private numeric worker PID for
attempt identity. No orders, account balances, credentials, messages, source
paths or exception text. Actual formal windows and participant decision counts
are separate: intraday has 720 market windows / 180 decisions, while ordinary
six-window cadence has matching counts. Reference prehistory uses 0 planned
matched predecessor sessions (no fictional trades); traded-v1 and continuous-v1
use 120 actual predecessor sessions. History advances only when actual
background matching for that session returned with the transaction idle;
formal counts only after full actual window/decision work completed, no active
transaction. A partially executed failing decision is not a completed decision.
At preformal boundary and terminal phase all declared completed units have
already returned successfully. Counts and elapsed/sample sequence do not
regress, and no progress sample itself proves score or report admission.

Publication: a single bounded <=4096-byte snapshot, temp file create-exclusive,
write/close/atomic replace, no fsync and no SQLite transactions/checkpoint or
per-trade durability changes. Count-only samples attempted at most once/sec
(monotonic clock), plus phase changes: initializing, history, preparing,
waiting_for_entrant, market, finalizing, sealing, compacting, verifying,
awaiting_terminal_ack, report_written, failed. Important phase edges may skip
inapplicable work. Optional diagnostic I/O failures (including Windows
replace-sharing races) retain the last complete sample, with best-effort
cleanup of this writer's temporary file; no retry loop or market failure solely
because publishing progress failed. Atomic replacement protects readers from
partial writes, not machine-power-loss persistence. Long blocking phases
intentionally retain the last sample; stale means no recent observation, not a
claim that the process is hung.

## Operator interface wiring

Suggested authenticated route GET /control/runs/{run_id}/economic-progress:
import EconomicProgressView and economic_progress from
marketworld.control.economic_progress, use response_model=EconomicProgressView
and the existing operator authentication/throttling conventions, return
economic_progress(registry, run_id). The returned fields are run_id,
state (authoritative registry RunState), phase,
history_completed/planned, market_completed/planned,
decisions_completed/planned, elapsed_ms, sample_seq, stale. Phase and counts
are nullable for queued, unknown legacy sample, malformed/oversize/missing
diagnostic or stale worker identity. The file is never read using an arbitrary
path or the generic artifact endpoint. Checked source paths, bounded read,
strict schema and typed settings validate count totals/stride; private worker
PID is matched to registry owner and never returned. Active sample age over
30 seconds (ordinary cadence can be 20s) is stale; paused/interrupted/failed/
cancelled are stale. Registry completed plus actual report_written sample
is final, nonstale. Registry completion/failure/cancel always wins a race with
the worker sample. Missing final sample does not synthesize completed counts.
No percentages extrapolated, no score based on progress. No API routing or
generated OpenAPI snapshot is included in this backend slice.

The ordinary completed report and market/commit semantics remain unchanged;
optional diagnostic files add a small genuine workspace footprint and wall
time. Actual local worker and exact semantic receipt/state/score comparisons
test this boundary; native Windows replacement sharing behavior remains
pending native validation.


The live typed worker test also performs actual HTTP-entrant cancellation while
waiting for readiness, without receiving or exposing its private credential.
The last snapshot remains noncompleted and stale while registry state is
CANCELLED. Typed economic pause/resume remain prohibited, as before.

## Windows concurrent publication regression (2026-12-28)

The exact consolidated candidate d114e7f passed native Edge, the paired
contestants, both million-action gates and the other scope workflows, but one
full Windows regression test
[`test_atomic_reader_and_failed_replace_keeps_previous_complete_sample`](https://github.com/111ignore6/marketworld/actions/runs/52132918772)
failed when its direct (unprotected) raw test read encountered Windows
sharing `PermissionError` during atomic replace. The operator API already
caught such I/O errors and returned a stale null view, rather than malformed
progress. The worker's previous complete sample remained authoritative.

The corrected reader reattempts only a `PermissionError`, three attempts in
total with 10 ms maximum added sleep; all persistent or malformed reads
remain fail-closed. The concurrent test now drives the actual registry-backed
operator reader, verifies monotonic validated samples and wholly stale/null
views only, and independently checks every successful raw open for complete
JSON. It injects a transient sharing denial (must recover), persistent denial
(must remain stale/null), and malformed JSON (must not be retried or admitted).
Writer cadence, no extra SQLite writes, atomic replacement and final complete
sample requirements are unchanged. Native Windows regression is required for
the correction; the failed prior test is not counted as a pass.
