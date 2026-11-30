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
- [ ] Versioned identity and scopes.
- [ ] Revision-bound permission-filtered observations.
- [ ] Typed actions and durable receipts.
- [ ] Request fingerprint and idempotency semantics.

## M3 — evidence and persistence
- [ ] SQLite schema and migrations.
- [ ] Atomic transaction/evidence/receipt persistence.
- [ ] Interaction journal and content hashes.
- [ ] Process-crash recovery and independent archive restore.

## M4 — scenarios and evaluation
- [x] Seeded, domain-isolated RNG streams.
- [ ] Explicit scenario configuration and versioned event definitions.
- [ ] Information asymmetry, source reliability and noisy reports.
- [ ] Manipulation, liquidity stress, regime changes and black-swan events.
- [ ] Independent metrics and optional composite score.

## M5 — productization
- [ ] Run orchestration and CLI.
- [ ] Operator UI and participant SDK.
- [ ] Reproducible benchmark packs and leaderboard.
- [ ] Documented reference performance run.
