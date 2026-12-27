# Native Windows grouped checkpoint bounded experiment

This is an experiment-only workflow, triggered by pushes solely to
experiment/windows-grouped-checkpoint (with an explicit same-branch job fence).
It is not a main/work branch full extreme acceptance check. Apply the grouped
checkpoint source/test patch first, then the experiment harness/workflow patch.

## Method

- Native windows-latest CPython 3.12; install the project wheel, dev tests and
  python-zstandard 0.26.0. The installed compatibility gate must actually
  identify native zstd 1.6.0 / cext on CPython 3.12. Unknown or unsupported
  runtime fails explicitly, never passes a performance fallback.
- Run grouped byte-parity unit tests on Windows, then two isolated subprocess
  arms sequentially. Each uses the original extreme economic configuration:
  100 companies / 1,000 background accounts; seed42 supply_crisis, 60-day
  (360-window) world, the original 4x depth inventory-v1, group64, V14 Lab,
  zstd-9 sealed prefix. Only the first 60 real windows are executed with the
  cash-only entrant reading committed observations/fill feed.
- Identical deterministic fixture credentials (test-only, no network listener),
  world inputs, matching and checkpoint schedule in both arms. Reference
  forces original tiny-chunk Zstd writer; grouped uses actual admitted native
  gate. Count actual calls during matching and require the selected path.
- Per-window observed budget checks, each arm 300 seconds sampled elapsed
  budget, 1 GiB sampled RSS and workspace, parent child-process wall limit
  320 seconds. Budget checks also occur across recovery and retained-frame
  validation. These are observed limits, not OS hard memory quotas. Partial
  aggregate records are atomically updated after committed complete windows.
- No terminal jump; recover the still-running prefix and compare current tick,
  semantic state fingerprint, exact committed action counts and fills, sealed
  prefix and durable hot event hashes, timeline head, retained checkpoint BLOB
  sizes and SHA256, actual DB file size and read-only recovery. Whole-file
  SQLite SHA256 is reported separately, not used as an equality gate because
  timestamp metadata can differ. Each arm verifies its own DB bytes unchanged
  by read-only proof.
- Under grouped native runtime, directly re-encode the actual retained latest
  checkpoint compact envelopes with their exact original base_hash, both old
  and grouped writers, and require both bit-for-bit equal the stored BLOB.
  These are fresh 60-window frames, not a claim to reproduce window 360.
- The aggregate records per-window wall/CPU/advance/background/observation
  times, checkpoint state, action/fill counts, early/late 10-window medians,
  gate/runtime IDs, and exact parity booleans. No assigned formal score,
  old bank balance, private account data, raw action records, tokens or raw
  checkpoints are exported.

Each subprocess writes its DB only into a temporary private directory. It is
deleted after the arm exits. The workflow uploads only summary.json
(including partial counts/observations/error class if a bounded arm fails).
If an arm exceeds its subprocess timeout, no further arm is dispatched, and
the latest complete progress is retained. All semantic parity flags must be
true or the workflow exits nonzero.

## Local smoke (not native certification)

The separate --local-smoke option uses only six actual windows and explicitly
labels its result local_smoke_verified, never verified_native_pair. It allows
development on a non-Windows runtime with the exact same compatible codec gate.
The workflow never enables it. The isolated Linux smoke on 7feebc plus grouped
patch produced 8,757 actions (all accepted), 1,528 fills in both arms, exact
hot-event digest, prefix/head, two checkpoint blob SHA256 and sizes, state
fingerprint and live recovery, exact DB size 3,420,160 bytes. The grouped
writer was exercised on four matching checkpoint calls and reference on
zero grouped calls; both actual retained frame re-encodings matched originals
bit-for-bit. All 11 strict parity checks true. This verifies harness mechanics
only; native Windows result and timings remain pending.
