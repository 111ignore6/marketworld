# Independent demonstration entrants

These two synthetic policies were independently authored from the public JSONL
contract by separate AI agents. They are illustrative participants, not trained
models, investment strategies or untrusted-code sandbox tests. No proprietary
model calls, network access, or MarketWorld imports are required. Use the exact
script hashes documented in the acceptance report, or calculate new digests for
a new experiment. Both read requests on stdin and write one reply on stdout.

- `python -I -S entrant_a.py --agent`: bounded one-lot price-history policy.
- `python -I -S entrant_b.py`: inventory-aware lagged mean policy.

Run them through the operator's `marketworld.scenarios.batch` or private holdout
runner with absolute script paths in the command array, and the script path and
SHA-256 in `artifacts`. Each entrant runs in an independent world matching the
same case and seed. The two example agents do not trade directly against each
other in the same order book. See [scenario contract](../../docs/scenario-events.md).
