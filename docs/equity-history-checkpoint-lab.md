# Append-only equity checkpoint prototype (opt-in)

The ordinary V14 reservation-history checkpoint keeps all per-participant equity
samples in the snapshot JSON. At a fixed checkpoint cadence, writing full
prefixes repeatedly costs O(participants × ticks²) serialized sample records.
This laboratory layout is **not the default** and does not change the
in-memory equity sampling, public scoring, state-fingerprint algorithm, or
normal V8/V14 layouts.

`lab-equity-history-v1` layers a distinct magic and envelope over the existing
reservation-history checkpoint (including its compact live reservation
index and reconstructable seen-order IDs). Select it at new V14 initialization
with `initialize_v10(..., engine="v14-lab", checkpoint_layout=...)` and
on subsequent `open_hybrid_manager(..., checkpoint_layout=...)` sessions.
A run cannot switch into or out of this layout once it has a checkpoint.
Generic read-only recovery auto-identifies the distinct magic. Disabled or
not-yet-started equity sampling is not admitted by the experimental writer.

The immutable `checkpoint_created` timeline marker carries the new closed
sample suffix in canonical tick-major JSON (signed equity integers and
nonnegative revision integers, ordered by a committed sorted roster), zstd
compressed and base64 encoded. The marker delta commits its raw byte count,
raw SHA256, roster SHA256, interval, first/end sample index, previous prefix
digest, base event sequence and base hash. The checkpoint state stores only
the cumulative prefix reference, not copied historical samples. The marker
and retained state blob are written in the same SQLite transaction; the
normal two-blob retention policy does not prune timeline markers. The
existing V14 hot range sealing and backup lifecycle preserves those unchanged
timeline payloads. No second database/sidecar or new table is introduced.

Recovery reconstructs all immutable marker deltas up to a candidate snapshot,
checks the exact prefix reference, roster, cursor, per-sample tick/revision
constraints, and retains normal checkpoint anchor, chain, replay, journal,
and account validation. A corrupt disposable latest checkpoint may fall
back to an older one; suffix replay validates each marker delta against the
actual replayed closed samples. A corrupt or incompatible immutable marker
fails closed, not as a missing score. If no snapshots are retained, genesis
replay validates every delta against actual samples. Canonical whole-state
fingerprints remain unchanged and still visit all samples once.

## Explicit prototype constraints

- This is a checkpoint-focused lab, not product promotion. The same full
  set of sample objects still resides in memory; this removes repeated
  serialization, not the intrinsic sample memory/RAM cost.
- Each delta is limited to 16 MiB raw and 512 KiB base64 text. This protects
  the shared 8 MiB default sealed-range budget in intended regular-cadence
  workloads. It is **not** a proof that arbitrary marker densities or a
  huge single advance are sealable. An overlarge delta fails explicitly;
  the already-committed advance is retained, and the experimental automatic
  checkpoint reports failure rather than silently deferring/skipping it.
- The history scan on recovery currently walks timeline markers in an
  additional pass. No claim of faster recovery, smaller final storage, or
  arbitrary event distributions until paired evidence establishes it.
- No format mix, automatic migration, historical checkpoint backfill, or
  fallback to silently writing legacy full-history blobs. New codec requires
  Zstandard.
- Marker equity values are operator evidence, not an entrant-facing feed.
  Do not release private raw databases to entrants.

## Reproducible checkpoint-focused test

On Linux, execute each arm in a separate process using the same checkout,
same interpreter, and an empty output directory. This deliberately exercises
100 firms, 1000 real registered domain accounts, 480 ticks, every equity point
for every participant, actual matched orders, 24 post-genesis checkpoints,
same V14 seal and compaction settings. It is not the full 100/1000 endogenous
economic agent workload. No real trading is involved.

```
python tools/benchmark_equity_history_lab.py result-lab lab
python tools/benchmark_equity_history_lab.py result-base base
```

Compare both `evidence.json` files, require identical semantic state
fingerprints and sample/action counts, and compare checkpoint time and
bytes separately from seal/recovery/compaction and overall peak RSS. Each arm
checks the sealed compact database SHA before/after independently reopened
recovery. Physical DB SHA need not match across the two layouts.
