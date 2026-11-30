# Engineering roadmap

## M0 — clean foundation
- [x] Private repository and package skeleton.
- [x] Integer-tick simulation clock.
- [x] Stable discrete-event kernel with event-limit time semantics.
- [x] Heap-backed price-time-priority order book with bounded stale-entry compaction.
- [x] CI and executable test certification.

## M1 — economic correctness
- [x] Account ledger in integer minor units.
- [x] Shared cash and inventory reservations across instrument books.
- [x] Order validation, cancellation, fees and settlement.
- [x] Balanced accounting journal and adversarial matching tests.
- [x] Multi-instrument portfolio and cross-instrument overcommit tests.

## M2 — participant contract
- [x] Run-scoped identity and permission scopes.
- [x] Revision-bound, permission-filtered observations.
- [x] Typed actions and receipts.
- [x] Request fingerprint and idempotency semantics.
- [x] Versioned HTTP participant API.

## M3 — evidence and persistence
- [x] SQLite schema and versioned migration baseline.
- [x] Atomic action, receipt, and normalized trade persistence.
- [x] Hash-chained run timeline.
- [x] Process-restart recovery by deterministic replay.
- [ ] Periodic checkpoint export/import and independent archive restore.
- [ ] Multi-process run ownership and lease enforcement.

## M4 — scenarios and evaluation
- [x] Seeded, domain-isolated RNG streams.
- [ ] Explicit scenario configuration and versioned event definitions.
- [ ] Information asymmetry, source reliability and noisy reports.
- [ ] Manipulation, liquidity stress, regime changes and black-swan events.
- [ ] Independent metrics and optional composite score.

## M5 — productization
- [x] Initial local operator CLI.
- [ ] Operator UI and participant SDK.
- [ ] Reproducible benchmark packs and leaderboard.
- [ ] Documented reference performance run.
