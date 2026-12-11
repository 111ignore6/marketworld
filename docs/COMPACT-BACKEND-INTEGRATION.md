# Compact backend integration

## What exists

| Component | Per order | Reference | Status |
|---|---:|---:|---|
| `CompactOrderBook` | 120.1 B | 535.8 B | differential tests pass, drop-in through `Exchange(book_factory=...)` |
| `CompactLedger` | 116.0 B | 231.2 B | differential tests pass, drop-in through `Exchange(ledger_factory=...)` |
| Both in one exchange | 304.3 B | 697.7 B | differential test through the real submit path |

## Order history and replay (2026-12-12)

At 300 matched pairs the compact writer previously reported a different live
fingerprint from its independent replay. The earlier attribution to advance_run
was incorrect. A run with just submissions reproduced the mismatch before any
advance, checkpoint, or seal. Its full export already matched the default run
byte for byte. Only the streaming encoder emitted an empty seen_order_ids array.

Default books share one exchange-wide set. Compact books keep their own ID
tables. Exchange._sorted_seen_ids now reads the shared set once or sorts the
per-book histories together. Exchange rejects duplicate IDs across instruments
before accepting orders. This avoids a second full set during export and keeps
IDs for completed and cancelled orders. Both encoders use the same ordering.
The checkpoint format, matching rules and transaction boundaries are unchanged.

The regression tests in tests/test_state_stream.py cover matches, resting
orders and multi-instrument cancellation with and without journal entries.
With MARKETWORLD_COMPACT_BACKENDS=1, the Windows V14 harness passed independent
recovery at 300 pairs each for matched, resting, cancel, multi and mixed using
short IDs and lab-reservation-history-v1.

Checkpoint restoration still constructs reference OrderBook objects. Matching
fingerprints establish logical equivalence, not compact memory use after
restart. Keep compact backends opt-in pending scale and resource validation.

## Windows correctness screen

The same configuration at 50,000 matched pairs (100,000 durable actions)
retained 4,284,416 bytes for V14 versus 32,247,808 bytes for V8 (86.71% less).
The sampled workspace peak was 48,115,551 bytes at 100 ms intervals, a lower
bound. Maximum worker peak working set was 106,831,872 bytes. Across all six
runs live and independently recovered states matched the reference, semantic
evidence matched, raw representation differed and source bytes were unchanged.
This run overlapped tests. It is neither a latency baseline nor million-scale
certification. Local pytest reported 1,395 passed, 49 skipped and 2 warnings.
