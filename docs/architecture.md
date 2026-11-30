# Architecture baseline

MarketWorld is a modular monolith. Package boundaries are domain boundaries, not deployment boundaries.

- `simulation`: integer logical clock and deterministic discrete-event kernel.
- `market`: per-instrument order books, shared participant portfolios, matching, settlement and ledgers.
- `participants`: run-scoped identity, scopes, observations, actions, idempotency and receipts.
- `scenarios`: deterministic domain-isolated random streams, exogenous events, information channels and shocks.
- `evidence`: interaction journal, hashes, run manifests and verification.
- `storage`: SQLite schema, WAL transactions, replay timeline, checkpoints and archive lifecycle.
- `evaluation`: versioned independent metrics and optional composite score.
- `api`: versioned external protocol; domain rules do not belong in handlers.

## Determinism

All simulation ordering uses integer logical ticks and explicit sequence numbers. Random streams are derived from the experiment seed and a stable namespace using SHA-256, not Python's process-randomized hash. Scenario subsystems must not share a global RNG. Financial values use integer price ticks and currency minor units, never binary floating-point.

## Market and accounting

The current market core uses a heap-backed price-time order book with lazy cancellation and bounded stale-entry compaction. Each instrument has its own book; all books in one exchange share the same participant cash and inventory ledger. Order matching is previewed without mutation, then ledger preflight copies only accounts and reservations touched by the action. The historical journal is append-only and is not copied per order.

## Persistence and recovery

SQLite is the initial single-node authoritative store. WAL mode, foreign keys, bounded cache settings, and incremental vacuum are configured centrally. Participant actions and their receipts are committed in one database transaction with normalized trade rows and a SHA-256 hash-chained timeline. A repeated idempotency key is resolved from the durable timeline before the action is executed again.

On restart, the run manager verifies the timeline hash chain, rebuilds the run from its immutable configuration and initial participant allocations, then replays state transitions and accepted actions in sequence. It verifies recovered ticks, market revisions, and receipt acceptance. This is deterministic replay, not a full-state snapshot per action.

Persistent scenario events use a typed envelope (event ID, event type, schema version, logical tick, canonical JSON payload) and an explicit handler registry. Scheduling is appended to the hash-chained timeline before the event is enqueued. Recovery rebuilds the event queue from those schedule records and deterministically dispatches handlers when the replay reaches the corresponding logical tick. The first built-in event is an instrument-level trading halt; it is visible in market snapshots, blocks new orders, and leaves cancellation available. Opaque callback closures remain non-durable and are retained only for isolated in-process tests. Handler semantics must remain deterministic and schema changes must increment the event schema version. Checkpoint acceleration and independent archive restore remain future work.

## Storage lifecycle

- Runtime: active run configuration, participant credential digests, action/receipt timeline, and normalized fills.
- Checkpoints: periodic compressed state images, introduced after state export/import is certified.
- Archive: immutable closed-run evidence and manifests.
- Scratch: disposable derived data and test workspaces.

The current implementation is single-process/single-writer per database file. Multi-process run ownership and leases are not yet implemented.
