# What blocks the compact backends from being used by a run

## What exists

| Component | Per order | Reference | Status |
|---|---:|---:|---|
| `CompactOrderBook` | 120.1 B | 535.8 B | differential tests pass, drop-in through `Exchange(book_factory=...)` |
| `CompactLedger` | 116.0 B | 231.2 B | differential tests pass, drop-in through `Exchange(ledger_factory=...)` |
| Both in one exchange | 304.3 B | 697.7 B | differential test through the real submit path |

## The blocking point

A run cannot use them yet. `export_run_state` serialises the book by reading its
private attributes directly:

```
src/marketworld/runs/checkpoint.py:541
    for item in sorted(book._resting.values(), key=lambda item: item.sequence)
E   AttributeError: 'CompactOrderBook' object has no attribute '_next_sequence'
```

`checkpoint.py` reads `_resting`, `_next_sequence`, `_next_trade_number` and the
heap layout. The compact book has none of those: it keeps columns indexed by slot.
So the moment a run containing one is checkpointed, serialised, or recovered, it
fails.

This was not caught earlier because the compact book was tested in isolation and
through `Exchange`, and neither path exports state.

## What the fix requires

The serializer needs a state view that both implementations provide without
materialising the state — a small protocol rather than private attributes:

- `iter_resting()` yielding `(order_id, order, remaining, sequence)` in sequence
  order;
- `next_sequence` and `next_trade_number` as properties;
- for the ledger, `iter_reservations()` yielding the same fields the export writes.

For the compact book that iterator walks the slot columns; for the default book it
walks the dict. The point of the protocol is that the export never builds a
dictionary of resting orders, which is the same shape of fix as the streaming
fingerprint.

## Cost and risk

`runs/checkpoint.py` is inside the certified boundary, so this change requires a
new 100k screen before any further certification. Recovery must rebuild runs with
whichever implementation wrote them, and the checkpoint format must stay
byte-compatible for existing files, so the protocol has to reproduce the current
JSON exactly — the same differential approach used for the streaming fingerprint,
with a byte comparison against the current export on real runs.
