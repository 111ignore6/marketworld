# Versioned checkpoint layout selection

Status: implemented as an opt-in writer capability; not the default checkpoint format and not a storage-format promotion.

## Purpose

The reservation-history layout reduces checkpoint payload redundancy by deriving reservation fields from resting orders and externalizing the historical seen-order-id set. The historical ID set is reconstructed from the verified timeline prefix during `RunManager` recovery. It must never be inferred only from currently live orders, because cancelled order IDs remain part of the idempotency history.

## API

```python
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION

manager = RunManager(
    store,
    checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
```

For an isolated hybrid candidate, the same option is available through:

```python
with open_hybrid_manager(
    database_path,
    checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
) as manager:
    manager.checkpoint_run(run_id)
```

The option selects the codec for newly written checkpoints. The codec identifier is stored with each checkpoint row and checkpoint marker. Decoding is selected from that persisted identifier, so a default-configured manager can still recover an existing reservation-history checkpoint. Selecting the default writer layout later writes future checkpoints in the default codec; it does not rewrite old blobs.

The reservation-history layout requires the optional Zstandard dependency (`marketworld[storage-next]`). Construction with this layout fails early if Zstandard is unavailable. The default layout remains unchanged.

## Correctness and compatibility rules

- The checkpoint envelope, timeline marker, state hash, and hash-chain checks remain mandatory.
- Recovery reconstructs historical seen-order IDs from the verified timeline prefix before accepting new participant actions.
- Existing zlib and Zstandard checkpoints remain readable.
- A malformed, unsupported, or corrupt lab checkpoint follows the existing checkpoint fallback/replay path.
- The lab layout remains opt-in. This implementation does not make it the default and does not claim 1M certification.

## Benchmark integration

The V14 online-storage certification now selects the layout through `RunManager` and `open_hybrid_manager` rather than mutating imported service-module functions inside the worker process. This exercises the same explicit selection path exposed to application code.

The existing 100k screen remains historical evidence for its recorded source SHA. The native selection path must pass the current quality suite and the V14 focused semantic-recovery test before it is used for a new certification run. A new full 100k screen and the million-action finalist matrix are still separate acceptance gates.

## Measured evidence (2026-12-08)

Two runs now inform the promote-or-not question; neither settles it.

**At 100,000 actions** the layout screen measured both writers over all 20 case
groups (`docs/V14-SCREEN-RESULT-100K.md`). The reservation-history layout clears
the 80% retained-family reduction in **20 of 20** groups; the default writer
clears **13 of 20**, missing every `long` group for `cancel`, `mixed` and
`resting`, plus `short-resting-zstd-5` at 79.81%. That is the strongest evidence
for promotion gathered so far, and it points one way.

**At 1,000,000 actions** the pilot could not separate the layouts at all: with a
64 MiB uncompressed checkpoint budget, both writers skip the checkpoint
(`checkpoint_seconds: null`), so both produce a byte-identical file family of
90,460,160 bytes and an identical 83.84% reduction
(`docs/V14-MILLION-PILOT-RESULT.md`). The layout difference lives in the
checkpoint codec; with no checkpoint retained, there is nothing to compare.
Memory is also layout-independent at that scale (2.66 GiB default, 2.78 GiB lab),
and both fail the same RSS gate for a reason that has nothing to do with layout.

Correctness is equal: both layouts recover to the exact reference state and both
verify their chains.

## Why the status is still "opt-in"

The promotion question is decided at the certified scale, and at that scale the
checkpoint does not exist. A 20-of-20 screen at 100k is a good sign, not a
certification: it is 10% of the action count the certification names.

## What would justify promotion

1. A certified batch at a scale where the checkpoint fits the budget, so the
   codec difference is actually exercised and measured rather than skipped.
2. That batch showing the reservation-history advantage surviving at that scale,
   not just at 100k.
3. Recovery from a real reservation-history checkpoint proven at that scale, not
   only in unit tests.

Until those exist, the writer stays opt-in and the default writer stays the
default. Nothing here weakens the layout: it is the better writer on every
measurement that could see it.
