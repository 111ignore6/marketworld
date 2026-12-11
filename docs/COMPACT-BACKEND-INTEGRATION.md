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

## Compact checkpoint recovery (2026-12-12)

With the switch enabled, recovery now loads live orders directly into compact
columns in sequence order. Slot order breaks equal-price ties. Both the next
order sequence and next trade number come from the checkpoint. Original
quantity and remaining quantity stay distinct. Consuming restore may sort
the decoded list in place. Ordinary restore leaves the input untouched.

Only live orders carry instrument information in the snapshot. The exchange
keeps the IDs of closed orders, while compact books retain their live IDs
and subsequent submissions. For lab-reservation-history-v1 the recovery
audit requires the accepted prefix to cover every live ID before storing
the remaining historical IDs. This avoids both missing duplicate checks
and double-counting live IDs in the fingerprint.

The five 300-pair scenarios above passed again after this change. Independent
state and semantic evidence matched V8, and the audit left source bytes
unchanged. Tests cover shuffled rows, continued matching, cancellation,
cross-instrument ID reuse, missing history and reopening with the default
backend. The checkpoint reader still restores the reference portfolio ledger.
Keep the compact option disabled by default pending larger resource tests.

## Earlier Windows correctness screen (76c9571, before compact recovery)

The same configuration at 50,000 matched pairs (100,000 durable actions)
retained 4,284,416 bytes for V14 versus 32,247,808 bytes for V8 (86.71% less).
The sampled workspace peak was 48,115,551 bytes at 100 ms intervals, a lower
bound. Maximum worker peak working set was 106,831,872 bytes. Across all six
runs live and independently recovered states matched the reference, semantic
evidence matched, raw representation differed and source bytes were unchanged.
This run overlapped tests. It is neither a latency baseline nor million-scale
certification. Local pytest reported 1,395 passed, 49 skipped and 2 warnings.

### Recovery allocation probe at 6e2d25c

Windows, CPython 3.14, one pre-decoded snapshot from the state-stream test
builder (resting, 10,000 submissions, seed 17). Each non-consuming restore
exported exactly the input state. With tracemalloc started immediately before
from_state and stopped before export, reference / compact / compact / reference
retained 4,447,713 / 1,958,415 / 1,958,287 / 4,446,433 bytes respectively.
Peaks were 4,981,899 / 2,054,185 / 2,053,833 / 4,980,275 bytes. This measures
incremental Python allocations and excludes the input, not process RSS.

In a separate untimed-GC, untraced comparison (eight pairs alternating order),
median restore time rose from 77.69 ms to 123.51 ms. The 56% reduction in
retained allocations comes with a 59% restore-time regression on this sample.
This excludes SQLite reads, decoding, prefix auditing, and suffix replay.
