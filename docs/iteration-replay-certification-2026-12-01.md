# Iteration report — replay certification and lifecycle recovery

Date: 2026-12-01  
Branch: `work/clean-foundation`  
Repository: `111ignore6/marketworld`

## Outcome

This iteration strengthened the evidence/recovery boundary and completed a clean GitHub Actions quality run.

Final certified code commit: `5478e0afca2dbfef9fb6d8d759b18e0d5d1ca1e7`  
Documentation follow-up: `591f474532a92d3e8411186f4beb38610b1347ca`

CI run: [quality #187](https://github.com/111ignore6/marketworld/actions/runs/46464699249)

## Implemented

1. Live participant actions and timeline replay use the same action executor.
2. Recovery compares complete receipts, including ordered normalized fills, cancellation details, rejection fields, and market revision.
3. Replay verifies request fingerprints, action scope, event tick, and advance response values.
4. Participant allocations are reconstructed in original registration timeline order.
5. Start now uses an immutable `StartPlan`; start, pause, and resume persist the transition before applying in-memory state.
6. Unexpected partial execution failure records a `last-committed-prefix-v1` failure marker at the last durable tick, quarantines speculative memory state, and recovers only the committed prefix.
7. Fault-injection tests cover receipt mismatches, inconsistent advance evidence, lifecycle write failures before/after commit, start apply failure, partial scenario failure, and registration order.
8. Architecture, roadmap, README and AI handoff instructions were updated.

## Verification

GitHub Actions on Python 3.12:

- `ruff check .`: passed
- `mypy`: passed
- `pytest -q`: **139 passed**
- Total: passed; no test failures.

One dependency warning remains: Starlette currently warns that its TestClient integration with `httpx` is deprecated and recommends `httpx2`. This did not fail the run and should be reviewed as part of dependency compatibility maintenance.

The successful run tested code commit `5478e0a`. The later `591f474` commit changes only this report in `AGENTS.md` to record the verified CI result.

## Important limits

- Full Plan–Record–Apply is not complete for order submission, cancellation, scenario execution, or time advancement.
- Last-committed-prefix recovery deliberately fails the run; it is not rollback of partially mutated in-memory objects.
- Checkpoint serialization/import, suffix replay, independent archive anchoring, and multi-process lease/fencing epochs remain unimplemented.
- CI does not replace a Windows 11 local validation pass.
- No performance improvement is claimed by this iteration; replay now performs more semantic comparisons, so recovery time must be measured.

## Next engineering slice

Implement a versioned, canonical checkpoint state contract before writing serializers. It must cover:

- logical clock, event sequence, pending durable scenario events, and deterministic ordering;
- each order book's active orders, priority sequence, and cancellation/deduplication state;
- accounts, reservations, inventory, journal/accounting invariants, and fees;
- instrument trading state, last marks, and market revision;
- random stream namespace and exact PRNG state without using pickle;
- equity sampling cursor and samples;
- checkpoint schema version, configuration digest, timeline head sequence/hash, and state digest.

Acceptance must compare uninterrupted full replay with checkpoint-plus-suffix replay under identical subsequent actions, scenario events, and random draws. Unknown schema versions, mismatched timeline anchors, invalid invariants, and non-canonical payloads must fail closed. Measure serialized bytes, compression ratio, snapshot CPU time, restore CPU time, and memory; do not checkpoint by copying the complete historical journal.
