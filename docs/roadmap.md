# Engineering roadmap

## M0 — clean foundation
- [x] Private repository and package skeleton.
- [x] Integer-tick simulation clock.
- [x] Stable discrete-event kernel.
- [x] Initial price-time-priority order book.
- [ ] CI and executable test certification.

## M1 — economic correctness
- Account ledger in integer minor units.
- Cash and inventory reservations.
- Order validation, cancellation, fees and settlement.
- Accounting invariants and adversarial matching tests.

## M2 — participant contract
- Versioned identity and scopes.
- Revision-bound permission-filtered observations.
- Typed actions and durable receipts.
- Request fingerprint and idempotency semantics.

## M3 — evidence and persistence
- SQLite schema and migrations.
- Atomic transaction/evidence/receipt persistence.
- Interaction journal and content hashes.
- Process-crash recovery and independent archive restore.

## M4 — scenarios and evaluation
- Seeded scenario RNG and explicit scenario configuration.
- Information asymmetry, source reliability and noisy reports.
- Manipulation, liquidity stress, regime changes and black-swan events.
- Independent metrics and optional composite score.

## M5 — productization
- Run orchestration and CLI.
- Operator UI and participant SDK.
- Reproducible benchmark packs, leaderboard and reference performance run.
