# Million-action pilot result: the 1 GB RSS gate is the wall

Run 48135936271, pilot mode, dispatched at pinned screen `70de757`, measured
2026-12-08.

## What ran

One batch: 5 workloads are not involved here - the pilot is fixed to
`resting` / `long` / `zstd-5`, 1,000,000 durable actions, both repetitions, on
`windows-latest`. Both repetitions reached the acceptance gates and both failed
on the same three.

## Verdict

`certification_status: failed`. **17 of 20 gates pass; the three that fail are
all the same gate**: peak RSS at or below 1 GB.

```
FAIL all_worker_stage_peak_rss_le_1gb = False
FAIL v14-default_peak_rss_le_1gb      = False
FAIL v14-lab_peak_rss_le_1gb          = False
```

## Corrections: four measurements were measuring the instrument

Sections below were written as the investigation went. Four of the numbers in them
turned out to include the measuring apparatus, and the later sections supersede the
earlier ones. Read this table first.

| # | What was wrong | Effect | Superseded by |
|---|---|---|---|
| 1 | `_profile_persistent` starts `tracemalloc`, whose overhead grows with allocations | the 2.40 KB/action curve; the real plain write path is **0.76 KB/action** | "The engine's own write path fits" |
| 2 | `_deterministic_clock` patched the clock with a `Mock`, which logs every call | generate-v8 **-75%**, online **-52%** at 200k | "The harness was recording every clock call" |
| 3 | `GroupWriter` stayed referenced after its block, holding a full run state | online 50k **178 -> 142 MB** | "The certification path holds more than one state" |
| 4 | the manager opened for advance/fingerprint stayed referenced | online 100k **238 -> 210 MB**, live orders 200k -> 100k | same |

The engine's own cost is now known: about 0.76 KB per action, roughly 792 MB at one
million. What is still open is the certification harness, which holds two states
one after the other and therefore peaks near twice the engine's footprint.

## The numbers

| Stage | peak RSS | sampled workspace | wall seconds |
|---|---:|---:|---:|
| generate-v8 | 2,388,090,880 | 559,614,005 | 1,422.6 |
| online-v14-default | 2,656,497,664 | 856,224,733 | 867.5 |
| online-v14-lab | 2,775,080,960 | 856,759,832 | 880.5 |
| verify-v14-default | 1,527,656,448 | 650,399,055 | 213.5 |
| verify-v14-lab | 1,521,717,248 | 650,934,198 | 214.5 |

- Peak across all stages: **2,775,080,960 B (2.78 GB)** against a 1,000,000,000 B
  budget - 2.78x over.
- Sampled workspace peak: 856,759,832 B (0.86 GB), which **passes** the 1 GB
  workspace gate.
- Retained file family: 90,460,160 B for both layouts against a 559,611,904 B V8
  source - **83.84% reduction**, which **passes** the 20% gate comfortably.
- Write throughput 4,192-4,235 actions/second; independent recovery 137 s.

## Two findings, not one

**1. The failure is memory, not storage.** Every correctness and size gate
passes: exact independent state match for both layouts, hash chain verified,
evidence equivalence, unchanged sources, file family at 17% of V8. What fails is
the resident set of the process holding a million-action resting book in memory.
The reference generator fails it too (2.39 GB), which is independent evidence
that this is not a V14 layout property.

**2. The layout comparison is degenerate at this scale.** Both layouts report the
byte-identical file family (90,460,160 B) and the identical reduction (83.84%).
The reason is in the report: `checkpoint_seconds: null` for both arms - both
checkpoint attempts were skipped by the 64 MiB uncompressed budget (see
`docs/V14-MILLION-CHECKPOINT-BUDGET-FINDING.md`). The difference between the two
layouts lives in the checkpoint encoding; with no checkpoint retained, there is
nothing for the pair to differ on.

## How memory scales (two-scale estimate)

The 100k screen and this pilot measured the same case (`resting`, `long`,
`zstd-5`) on the same runner image:

| Scale | v14-default RSS | v14-lab RSS |
|---|---:|---:|
| 100,000 actions | 532,676,608 (508 MiB) | 398,573,568 (380 MiB) |
| 1,000,000 actions | 2,656,497,664 (2.47 GiB) | 2,775,080,960 (2.58 GiB) |

A straight line through those two points gives roughly **2.4-2.7 KB of resident
memory per durable action** for this workload. Two points from two separate
runner instances are an estimate, not a fit: run-to-run variation on this order
of magnitude is not measured here, and the 100k and 1M runs are different
dispatches. But the order of magnitude is unambiguous - memory grows linearly
with action count, and it does so at about 2.5 KB per action.

The consequence is arithmetic: a 1,000,000,000-byte budget is spent after
roughly **300,000 to 370,000 actions** at this workload, not a million. Getting a
million resting actions under 1 GB means cutting resident memory per action by a
factor of about 2.8, not trimming an overhead.

## Where the peak comes from (local attribution at 25k)

A local `resting` run at 25,000 pairs, sampled every 250 ms:

- peak RSS **91.8 MB**, but RSS **34.3 MB after the run** and **32.0 MB after
  `gc.collect()`**. The peak is transient, not a retained book.
- SQLite's own allocator reports **7.0 MB** after the actions
  (`after_actions_allocated_bytes`), so the growth is not the page cache.
- `tracemalloc` reports a Python peak of about **33 MB** and a retained Python
  heap of **0.4 MB** at the end.
- The peak lands in the last ten percent of wall time, after the writes finish,
  not during them.

So at 25k the resident cost is neither the retained order book nor SQLite: it is
a transient allocation in a late phase, roughly 2.6 KB per action of headroom
that is never returned to the operating system.

### What this does not yet explain

The obvious candidate was the checkpoint path serialising the whole state to
JSON before rejecting it for exceeding the budget - at 1M that document is about
468 MB. The A/B at 25k (91.7 MB with automatic checkpoints, 92.0 MB with
`MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS=0`) shows no difference, **but the run
produced no checkpoint file at all**: the default interval was never reached, so
the two arms did the same thing. That A/B is a null result and proves nothing
either way; it must be repeated at a scale above the checkpoint interval, where
the JSON is large enough to show.

## The state itself is already over budget at 1M

The local 25k attribution and the checkpoint A/B both turned out to be dead ends:
the profiler harness never calls `RunEngine.checkpoint_run` at all (it only runs a
WAL `checkpoint_wal("PASSIVE")`), so no local experiment on that path can test the
checkpoint-serialisation hypothesis. Recorded so the next attempt does not repeat
it.

The pilot report already answers the question without a new experiment. Its
`verify-*` stages replay the journal and materialise the full state:

| Stage at 1M | peak RSS |
|---|---:|
| verify-v14-default | 1,527,656,448 (1.42 GiB) |
| verify-v14-lab | 1,521,717,248 (1.42 GiB) |
| online-v14-default | 2,656,497,664 (2.47 GiB) |
| generate-v8 | 2,388,090,880 (2.22 GiB) |

A process that only replays the journal and holds the resulting state needs
**1.42 GiB** at a million actions. That is a floor for this state representation,
not a transient spike: it is measured while nothing is being written. The online
stages cost more because they also hold the write path, but even removing every
transient allocation would leave the state itself 42% above a 1 GiB budget.

So the conclusion does not depend on the unresolved question of which phase
allocates the last gigabyte: **at a million resting actions this state cannot fit
in 1 GiB without changing how the state is represented or where it lives.**

## The memory curve (measured, three scales)

The same `resting` write path, run locally at three action counts, peak RSS
sampled every 100 ms:

| actions | peak RSS | wall | SQLite file |
|---:|---:|---:|---:|
| 50,000 | 150,151,168 | 22.7 s | 14,028,800 |
| 100,000 | 270,442,496 | 46.0 s | 28,155,904 |
| 200,000 | 498,241,536 | 92.8 s | 56,553,472 |

That is a straight line to within a few percent: **about 2.40 KB of resident
memory per durable action**, with an intercept of roughly 30 MB. The earlier
two-point CI estimate (2.4-2.7 KB/action) lands inside this, which is reassuring
but not independent: the CI number used one of the same scales.

Solving the fit for a 1,000,000,000-byte budget gives roughly **404,000 actions**
for this write path. The CI harness measured 2.66 GB at 1,000,000 actions where
the fit predicts 2.43 GB, so the certification path costs about 10% more than
this local one; the crossing point there is closer to 370,000 actions.

## What the numbers imply for each way forward

- **Reduce resident memory.** The state alone costs about 1.5 KB/action at replay
  (1.42 GiB at 1M with nothing being written), and the write path about 2.4
  KB/action. A 1 GiB budget at a million actions allows about 1.0 KB/action, so
  this option needs the state representation cut by at least 1.5x and the write
  path by at least 2.4x. Halving a hash-map-heavy order book is plausible; the
  write path is the harder half.
- **Re-scope the gate.** The measured correspondence is 1 GiB at about 400,000
  actions for this harness, 370,000 for the certification harness. If the gate
  moves, this is the number to move it to, and it should be stated as a curve,
  not a single point.
- **Re-scope the batches.** Workloads that do not accumulate a million resting
  orders cost a fraction of this; the fitted 2.40 KB/action is specific to
  `resting`.

## Shape of the curve: two climbs, and the second one is higher

Sampling RSS every 200 ms through a 100,000-action `resting` run (47.4 s, peak
270.6 MB) shows the shape rather than just the maximum, in twenty equal time
buckets:

```
 41  54  72  83 100 114 126 137 157 171 187 197 | 125 115 | 142 172 196 223 245 271
 |----------------- write phase ----------------|  release  |----- replay/verify -----|
```

The write phase climbs steadily to 197 MB, everything is then released down to
115 MB, and the final replay/verification phase climbs again to 271 MB - higher
than the write phase that preceded it.

Two consequences for anyone attempting the memory reduction:

- Optimising the write path alone cannot reach a 1 GiB budget at a million
  actions, because the peak is set by the replay phase, not by the writer.
- The replay phase builds the whole state to compare it, so it is O(actions) by
  construction. Bringing it inside a budget means making verification streaming
  or block-wise, which is a different change from shrinking the order book.

This is consistent with the pilot's stage table, where `verify-*` peaks at
1.42 GiB while nothing is being written.

## What one batch costs

The pilot's stage wall times sum to exactly one hour:

| Stage | wall |
|---|---:|
| generate-v8 | 23.7 min |
| online-v14-default | 14.5 min |
| online-v14-lab | 14.7 min |
| verify-v14-default | 3.6 min |
| verify-v14-lab | 3.6 min |
| **total** | **60.0 min** |

The certification job itself ran 60.6 minutes, so the stage accounting is
complete. Both repetitions run as parallel matrix jobs, so a batch costs about
61 minutes of wall clock, not two hours.

The full matrix is twenty batches: **about 20 hours serial**. That is the number
to plan against before dispatching it, and it is another reason the paused
matrix needs a decision rather than a retry - twenty hours of runner time would
produce twenty copies of the same RSS failure.

Two thirds of a batch (38 of 60 minutes) is spent rebuilding the V8 reference and
writing the two candidate arms. The reference is deliberately rebuilt inside each
repetition for independence; sharing it across repetitions would cut a quarter of
the cost and weaken exactly the property the certification exists to show, so it
is not a free optimisation.

## Where the write path spends its peak (50k, measured)

Sampling RSS and the traced Python heap together through a 50,000-action `resting`
run, with `tracemalloc` running but no snapshots taken (snapshots themselves cost
tens of MB):

| Quantity | Value |
|---|---:|
| baseline RSS | 26 MB |
| peak RSS | 187 MB |
| peak traced Python heap | 63 MB |
| remainder (native, allocator, SQLite) | 98 MB |
| SQLite's own allocator after the actions | 14 MB |

The same run without `tracemalloc` peaks at 150 MB, so tracing costs about 35 MB
here; correcting for it leaves roughly **63 MB Python heap and 61 MB native** at
50,000 actions. Both halves scale, which is why the 1M online arm lands at 2.6 GB:
about 1.26 GB of Python objects and about 1.2 GB that Python's allocator and
SQLite hold.

The Python half is not the order book. The book is 536 B/order and the whole run
state is 749 B/order, i.e. about 37 MB at 50k; the remaining ~26 MB is transient
per-action material - batch rows, trade lists and journal entries built before
they are flushed. That transient churn is the third lever, alongside the state
(compact book) and the verification copy (streaming fingerprint).

## The mixed batch failure is not the checkpoint budget

The mixed run died in `verify-v14-lab` with a bare `RuntimeError`. Replaying the
same stages locally at 20k and 200k actions passes end to end, and at 200k the lab
layout writes two checkpoints of 1,164,716 and 1,164,711 bytes. Extrapolated
linearly, a 1M checkpoint would be about 6 MB, an order of magnitude below the
64 MiB budget. So the budget that stops the `resting` workload does not explain
the `mixed` failure.

The verify stage raises `RuntimeError` for seven distinct conditions; the one that
fits an arm-specific failure is "`v14 online candidate differs from V8 reference`",
which means the semantic evidence comparison rejected the lab candidate at 1M but
accepted it at 200k. That points at the lab checkpoint round-trip at large sizes,
not at memory. Confirming it needs the failing run's message, which the stage
runner deliberately does not surface.

## The harness was recording every clock call

`_deterministic_clock()` patched the store's two clock methods with
`Mock(return_value=...)`. A `Mock` appends a `_Call` to `mock_calls` on every
invocation, and the certification writes one timeline row per action, so that log
grew with the workload and was counted in the resident set the gate measures.

Measured at two scales, before and after replacing the mocks with plain functions:

| Stage (mixed, 200k pairs) | Before | After | Change |
|---|---:|---:|---:|
| generate-v8 | 924.9 MB | 230.9 MB | **-75.0%** |
| online-v14 | 660.2 MB | 313.8 MB | **-52.5%** |
| verify-v14 | 218.9 MB | 218.3 MB | -0.3% |

At 20k pairs the same change takes the online arm from 116 MB to 81 MB and the
reference from 151.8 MB to 81.7 MB; the peak held 70,301 `_Call` objects and now
holds none.

Two consequences. First, the `all_worker_stage_peak_rss_le_1gb` failure in the
matched batch was driven by a 1227 MB reference peak, and most of that was the
call log, so the reference may not have been over the budget at all. Second, every
RSS number recorded before this fix measures the harness plus the engine, so those
runs cannot be compared with later ones.

## The engine's own write path fits; two measurement layers did not

Measured directly, with no profiler and no tracemalloc: a plain `resting` write
through `RunManager` peaks at 69.7 MB for 50k actions, 112.7 MB for 100k and
183.4 MB for 200k. The deltas are 0.86 and 0.71 KB per action, so the curve is
about **0.76 KB/action plus a 32 MB base**, which projects to roughly **792 MB at
one million actions**.

That is below the 1 GB gate. The 2.40 KB/action curve recorded earlier came from
`_profile_persistent`, which runs `tracemalloc` internally; tracing costs grow with
the number of allocations, so that curve measured the profiler as much as the
engine. The certification harness added a second layer on top: the fixed clock was
a `Mock` that logged every call (see the section above).

What remains real: the certification's online arm still has the hybrid writer, the
seal phases and, until the streaming change, a full state copy. Those are the
remaining terms, and they are now the only ones left to measure.

## The certification path holds more than one state

With the clock fixed, the online arm at 200k `resting` peaked at 571.6 MB while the
same work through a plain `RunManager` peaked at 183.4 MB. Releasing both retained
managers, the writer and the one opened for advance and fingerprinting, takes the
same arm to **377.4 MB** (100k: 238 -> 210 MB, with the live `Order` count falling
from 200,000 to exactly 100,000). The gap is the harness,
not the engine. Releasing the group writer before the next manager is opened took
the arm to 432.5 MB, and a traced run shows no live `Order` object at the moment
the next manager recovers, so the writer's copy is gone.

What is left is mostly the high-water mark: the write phase builds a state, then
the advance and fingerprint phases recover a second one, and freed memory does not
return to the operating system. Doing the advance and checkpoint through the
writer's own manager, instead of closing it and recovering, would remove that
second state; that change is not made yet.

### Tried and rejected: doing the advance on the writer's own manager

The obvious way to avoid the second state is to keep the writer open and run the
advance, the checkpoint and the fingerprint on `writer._manager`, so the state is
never recovered twice. Implemented and measured at 200k `resting`: **497.9 MB**,
against 377.4 MB for the two-phase version. It is 32% worse, because the checkpoint
serialisation then runs while the writer's transaction buffers are still live. The
change was reverted.

## The compact backends reach the certification path

With `MARKETWORLD_COMPACT_BACKENDS=1` the online arm at 200k `resting` peaks at
**325.9 MB**, against 377.4 MB with the reference structures: 13.6% less. That is a
smaller gain than the 30% seen through a plain manager, because this path's peak is
the high-water mark of two sequential states, and only the state itself shrank.

Put together, the 200k figures are 571.6 MB before any of the fixes, 377.4 MB after
releasing the two retained managers, and 325.9 MB with the columnar book and ledger.
A linear projection puts one million actions near 1.6 GB, still above the gate; the
remaining term is the harness holding one state after another, not the engine.

## Where the compact structures end up

Through a plain manager, resting, with the export out of the way:

| Scale | Reference structures | Compact book + ledger | Change |
|---|---:|---:|---:|
| 100k | 112.4 MB | 79.4 MB | -29.4% |
| 200k | 183.7 MB | **118.5 MB** | **-35.5%** |

The last step was the duplicate-id registry: the exchange kept a second copy of
every order id for the compact book, which already stores them in its own table.
Dropping that copy moved 200k from 127.5 to 118.5 MB.

Fitting the 200k point gives about 0.43 KB per action, roughly **430 MB at one
million actions**, against 792 MB for the reference structures.

The certification arm does not inherit that reduction. At 200k it peaks at 319.8 MB
with the compact structures against 118.5 MB for the same work through a plain
manager, so the harness adds about 1 KB per action on top of the state. Projected
to one million that is 430 MB of state plus about 1 GB of harness, roughly **1.4 GB**,
still above the gate. The harness overhead, not the engine, is what remains.

## The peak is in the seal phases, not the write

Sampling RSS every three seconds through a 100k `resting` arm with the compact
structures:

```
t=12-33s  write phase        61-76 MB, then a seal drops it to 59
t=39-42s  advance            69-82 MB
t=45s     first seal        173 MB
t=51s                       100 MB
t=54-70s  later seals       161-171 MB
```

The write phase is not the problem. Each seal phase opens a `GroupWriter`, and
`open_group_writer` calls `manager.get_run(run_id)`, which recovers a full run state
before the writer can do any work. That recovery alone costs about twice what the
plain run needs for the same state, and the seal phases run after the write, so
their peaks stack onto a high-water mark the write already set.

The next reduction is therefore in the storage layer, not the engine: a seal writer
needs the run head, not the whole run state.

## What this does not mean

- It does not show that the lab layout is worse. On size it is identical here,
  and at 100k it cleared the 80% screen in all 20 groups while the default missed
  seven (`docs/V14-SCREEN-RESULT-100K.md`).
- It does not invalidate the storage work: file family, chain integrity and
  independent recovery all pass at a million actions.
- It says nothing about the 19 remaining matrix batches: they will hit the same
  RSS wall for the same reason.

## The decision this needs

The 1 GB RSS budget and a million resting actions held in memory are in direct
conflict at the current engine design. There are three honest ways forward, and
loosening the threshold is not one of them:

1. **Reduce resident memory at this scale** - spill the resting book or the
   journal to disk and measure again. This is engineering work with a real
   chance of missing, because the book is the workload.
2. **Re-scope the gate** - decide, explicitly and in writing, that the memory
   budget applies to a smaller action count, and certify the size claims at 1M
   separately from the memory claim.
3. **Re-scope the batch** - certify 1M only for workloads that do not hold a
   million resting orders, and state that `resting` is certified at the largest
   count that fits the budget.

Until one of those is chosen, dispatching the 20-batch matrix would spend 20
hours of CI to produce 20 identical RSS failures.

## Provenance

Certification commit `a3877db`, screen run 48095947879, artifact
`v14-layout-million-windows-latest-r1` (report
`v14-layout-million-report.json`), diagnostics
`v14-layout-diagnostics-windows-latest-r1-attempt-1`
(`stage: acceptance-gates`, `status: failed`).
