# Architecture baseline

MarketWorld is a modular monolith. Package boundaries are domain boundaries, not deployment boundaries.

- `simulation`: integer logical clock and deterministic discrete-event kernel.
- `market`: per-instrument order books, shared participant portfolios, matching, settlement and ledgers.
- `participants`: identity, scopes, observations, actions, idempotency and receipts.
- `scenarios`: deterministic domain-isolated random streams, exogenous events, information channels and shocks.
- `evidence`: interaction journal, hashes, run manifests and verification.
- `storage`: schema, transactions, migrations and archive lifecycle.
- `evaluation`: versioned independent metrics and optional composite score.
- `api`: versioned external protocol; domain rules do not belong in handlers.

Determinism uses integer logical ticks, explicit sequence numbers and injected seeded RNGs. Random streams are derived from the experiment seed and a stable namespace using SHA-256, not Python's process-randomized hash. Scenario subsystems must not share a global RNG. Financial values use integer price ticks and currency minor units, never binary floating-point.

The current market core uses a heap-backed price-time order book with lazy cancellation and bounded stale-entry compaction. Each instrument has its own book; all books in one exchange share the same participant cash and inventory ledger. Order matching is previewed without mutation, then ledger preflight copies only accounts and reservations touched by the action. The historical journal is append-only and is not copied per order.

The authoritative persistent transaction must eventually commit accepted action, resulting ledger/market mutations, idempotency record, receipt and evidence metadata atomically. The current exchange provides lock-protected in-memory preflight/commit only; it is not yet durable. Network delivery is outside the transaction; a server write completion is not proof of client receipt.

Runtime, Archive and Scratch have separate lifecycles. Archive certification requires independent restore.
