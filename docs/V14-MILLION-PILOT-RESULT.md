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
