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

## Open: the compact live state and its replay disagree inside the harness

The compact backends pass every unit-level differential test, and a whole run with
them produces identical trades, identical exported state and identical recovery. In
the certification harness they do not: at 300 pairs on `matched` the online arm's
pre-seal fingerprint and the independently recovered fingerprint differ.

```
live pre-seal: 593e9848146cc0a4
recovered    : 0c6ce1ed0e394b62
```

What is established:

- the default structures pass all three workloads at 1000 pairs, so this is
  compact-specific;
- recovering the same candidate twice gives the same fingerprint, so recovery is
  deterministic;
- the recovered state equals the V8 reference's, so the durable rows are right and
  the live state is the one that differs;
- the harness runs four instruments, a hybrid candidate and the lab checkpoint
  layout.

Bisected, all eight combinations of those three replay correctly:

```
advance=False instruments=1 hybrid=False match=True
advance=False instruments=1 hybrid=True  match=True
advance=False instruments=4 hybrid=False match=True
advance=False instruments=4 hybrid=True  match=True
advance=True  instruments=1 hybrid=False match=True
advance=True  instruments=1 hybrid=True  match=True
advance=True  instruments=4 hybrid=False match=True
advance=True  instruments=4 hybrid=True  match=True
```

So instruments, the hybrid conversion, the checkpoint and `advance_run` are all
eliminated on their own. Tracing the live fingerprint after every seal inside the
real arm localises it:

```
seal 1 through=124 live=2b86839d...
seal 2 through=244 live=0ebfafb0...
seal 3 through=364 live=56746b07...
seal 4 through=484 live=81ac6c3d...
seal 5 through=606 live=0c6ce1ed...
online pre-seal fingerprint: 593e9848...
```

Fingerprinting inside that step isolates it to `advance_run`, not the checkpoint:

```
compact: after recovery e3f0b7e9 -> after advance 593e9848 -> recorded 593e9848
default: after recovery 258d6c6a -> after advance 0c6ce1ed -> recovered 0c6ce1ed
```

With the default structures the state after the advance is what an independent
recovery returns. With the compact ones it is not, and the recovered value equals
what the default run produces, so **the durable state is correct and the compact
live state is the wrong one**. The checkpoint does not change it further.

That rules persistence out. The defect is in how the compact book and ledger mutate
during `advance_run`.

A smaller probe through the group writer, without the seals that follow in the real
arm, shows both structures losing the advance's in-memory change when the manager
closes:

```
compact=False write=7bdf9260 recovered=7bdf9260 advance=4de9cdfe fresh=95b80639
compact=True  write=85368939 recovered=85368939 advance=b6f7cae3 fresh=adb1429c
```

So an advance is only durable once something commits it, and the real arm relies on
the seal phases after the advance to do that. The probe needs those seals to be
comparable with the harness; the compact-specific loss happens after they run. Until this is fixed the
compact backends stay behind `MARKETWORLD_COMPACT_BACKENDS=1` and out of any
certification claim.
