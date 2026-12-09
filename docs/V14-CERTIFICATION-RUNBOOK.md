# V14 layout certification runbook

How the million-action certification of the V14 checkpoint layout pair is
produced, and what has to be true before a run may be dispatched. The workflow is
`.github/workflows/v14-layout-million-certification.yml`; the program is
`src/marketworld/benchmarks/v14_layout_million_certification.py`.

## What is being certified

Two checkpoint layouts - `default` and `lab-reservation-history-v1` - are run
against the same V8 reference under the same workload, at 1,000,000 actions per
batch, and compared on size, memory, time and correctness.

The matrix is 20 batches: 5 workloads (`matched`, `resting`, `cancel`, `multi`,
`mixed`) x 2 identifier profiles (`short`, `long`) x 2 range codecs (`zstd-5`,
`zstd-19`). One dispatch certifies one batch; a `full-aggregate` dispatch
combines all 20 batch run IDs into the single summary.

A pilot dispatch is fixed by the workflow to `resting` / `long` / `zstd-5`. Its
job is to prove the million-action path works at all before 20 batches are spent.

## The provenance gate comes first

Certification is only meaningful if the code that runs is the code that was
measured. Two independent checks enforce that:

1. **The screen.** A 100k-action screen run produces an aggregate artifact whose
   summary records `benchmark_source_sha` and `workflow_commit_sha`. Those values
   are pinned into `SCREEN_PROOF` in the certifier and into the `EXPECTED_*`
   constants in the workflow.
2. **The boundary.** `validate_screen_source_compatibility` refuses to certify
   when any file that the screen measured changed after the screen commit. Only
   the six measured paths plus `docs/` may differ.

`verify-pinned-screen` re-checks the pinned run id, workflow SHA, artifact id,
artifact digest and the SHA-256 of the summary against GitHub before a single
action executes. A pin that does not match the artifact is a hard failure, not a
warning.

To check the pins without dispatching anything:

```bash
GITHUB_TOKEN=$(gh auth token) python -c "
import os
from marketworld.benchmarks.v14_layout_million_certification import (
    validate_pinned_screen_run_from_github,
)
validate_pinned_screen_run_from_github(
    repository='111ignore6/marketworld', token=os.environ['GITHUB_TOKEN'],
)
"
```

## Gates

A batch passes only when every gate below holds for both layouts. The thresholds
are constants in `online_storage_certification.py`; a runner cannot raise them.

| Gate | Threshold |
|---|---|
| Retained file family vs V8 | `<= 20%` of the V8 family bytes |
| Peak RSS | `<= 1,000,000,000` bytes |
| Sampled workspace peak | `<= 1,000,000,000` bytes |
| Independent recovery | recovered state must equal the reference exactly |
| Hash chain | must verify over the whole timeline |
| Durability | no weakening of the documented guarantees |

## Dispatch

```bash
# Pilot: resting / long / zstd-5, 1M actions
gh workflow run v14-layout-million-certification.yml \
  --repo 111ignore6/marketworld --ref work/next-stage-observatory \
  -f mode=pilot

# One batch of the matrix
gh workflow run v14-layout-million-certification.yml \
  --repo 111ignore6/marketworld --ref work/next-stage-observatory \
  -f mode=batch -f workload=matched -f identifiers=short -f range_codec=zstd-5

# Combine 20 completed batches
gh workflow run v14-layout-million-certification.yml \
  --repo 111ignore6/marketworld --ref work/next-stage-observatory \
  -f mode=full-aggregate \
  -f full_aggregate_request='{"request_id": "...", "run_ids": [...]}'
```

## A failure this pipeline already produced

The first two pilot dispatches died in `generate-v8` with `failure_type:
OtherError` and no traceback, because the workflow discards stage stderr. The
cause was measured locally: the reference checkpoint of a 100k-action `resting`
run is 46,758,968 bytes, which exceeds the 64 MiB uncompressed budget at roughly
143,521 actions. The certifier now records `checkpoint_skipped:
state_exceeds_budget` for the reference and for candidate arms instead of
aborting a completed write phase, since recovery replays the journal. Background
and numbers: `docs/V14-MILLION-CHECKPOINT-BUDGET-FINDING.md`.

The lesson worth keeping: a workflow that swallows stage stderr turns a
deterministic failure into a mystery. Preserve the child's output, or the next
investigation starts from zero.

## What is not automated yet

- Pins are updated by a reviewed commit; there is no bot that reads the summary
  and rewrites them.
- The 20 batch run IDs are collected by hand into the `full-aggregate` request.
- Nothing schedules the 20 batches; each dispatch is explicit.

## Reproducing one batch locally

Call `_run_stage` directly; it writes the same stage JSON and failure artefact the
workflow uploads, so a local failure is comparable with a CI one.

```python
from marketworld.benchmarks import online_storage_certification as online
online._run_stage("generate-v8", root, pairs, "long", workload="mixed")
online._run_stage("online-v14", root, pairs, "long", locator_fanout=8,
                  range_codec="zstd-5", workload="mixed",
                  checkpoint_layout="lab-reservation-history-v1")
online._run_stage("verify-v14", root, pairs, "long", locator_fanout=8,
                  range_codec="zstd-5", workload="mixed",
                  checkpoint_layout="lab-reservation-history-v1")
```

`locator_fanout` is not optional in practice: the underlying builder defaults it to
`None`, which produces a **version 10** locator, and the stage then refuses its own
bootstrap with `online bootstrap did not retain exact source evidence`. That error
is about the layout version, not about evidence quality. The workflow passes
`--locator-fanout 8`, which produces version 14.
