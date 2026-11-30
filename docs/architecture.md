# Architecture baseline

MarketWorld is a modular monolith. Package boundaries are domain boundaries, not deployment boundaries.

- `simulation`: logical clock and deterministic discrete-event kernel.
- `market`: instruments, orders, matching, trades, settlement and ledgers.
- `participants`: identity, scopes, observations, actions, idempotency and receipts.
- `scenarios`: seeded exogenous events, information channels and shocks.
- `evidence`: interaction journal, hashes, run manifests and verification.
- `storage`: schema, transactions, migrations and archive lifecycle.
- `evaluation`: versioned independent metrics and optional composite score.
- `api`: versioned external protocol; domain rules do not belong in handlers.

Determinism uses integer logical ticks, explicit sequence numbers and injected seeded RNGs. Financial values use integer price ticks and currency minor units, never binary floating-point.

The authoritative transaction must atomically persist accepted action, resulting ledger/market mutations, idempotency record, receipt and evidence metadata. Network delivery is outside this transaction; a server write completion is not proof of client receipt.

Runtime, Archive and Scratch have separate lifecycles. Archive certification requires independent restore.
