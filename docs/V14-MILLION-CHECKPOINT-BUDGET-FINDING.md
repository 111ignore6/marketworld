# V14 million pilot: the checkpoint budget blocks `resting` at 1M actions

**Date:** 2026-12-08
**Scope:** `generate-v8` stage of `v14_layout_million_certification`
**Status:** confirmed by local reproduction at 300k actions with the exact exception and traceback

## Finding

The million-action pilot cannot complete the `generate-v8` stage for the `resting` workload. The failure is not memory pressure, disk space or a Windows defect. It is a hard checkpoint size budget that the resting state exceeds at 143,521 actions.

## Evidence

### 1. The failure signature

Pilot runs [#48070242503](https://github.com/111ignore6/marketworld/actions/runs/48070242503) and [#48075636076](https://github.com/111ignore6/marketworld/actions/runs/48075636076) both died in `generate-v8`. The second run's diagnostics artifact reports:

```json
{"schema": "marketworld-online-storage-worker-failure-v1", "stage": "generate-v8",
 "status": "failed", "failure_type": "OtherError", "worker_exit_code": null}
```

`OtherError` is what `_safe_failure_type` returns for any exception whose class name is not in `_SAFE_FAILURE_TYPES`. `CheckpointError` is a `ValueError` subclass but its own class name is not in that list, so it collapses to `OtherError`. The stage runner also discards the worker's stderr (`stderr=subprocess.DEVNULL`), so the message never reaches the log.

### 2. What the checkpoint contains

Decoded from the local 100k `resting` run (`D:\aiuser\_mwlab\genv8-100k`, 100,000 durable actions):

| Component | Uncompressed bytes | Share |
|---|---|---|
| whole checkpoint JSON | 46,758,968 | 100% |
| `market.exchange` (books + ledger) | 46,756,796 | 100.0% |
| everything else (`config`, `kernel`, `random`, `scenario_event_ids`, ...) | < 1 KB | < 0.01% |

Compressed size of the same blob: 8,102,104 B (zstd, ratio 5.77). **467.6 bytes of checkpoint JSON per durable action**, essentially all of it open order book state.

### 3. The budget

`runs/checkpoint.py` defines `MAX_CHECKPOINT_BYTES = 64 * 1024 * 1024` (67,108,864 B). `_checkpoint_json_size` streams the encoded state and raises `CheckpointError("checkpoint exceeds the uncompressed size budget")` as soon as the running total passes the constant, so this is a hard stop during serialisation rather than a post-hoc validation. The same constant is used as the decompression window and output ceiling on restore.

Linear projection from the two measured points:

| Workload scale | Checkpoint JSON | vs 64 MiB budget |
|---|---|---|
| 100,000 actions (measured) | 46.8 MB | fits |
| 143,521 actions (computed) | 67,108,880 B | first count that exceeds the budget |
| 300,000 actions (measured) | over the limit | stage failed |
| 1,000,000 actions (pilot) | 467.6 MB | 7.0x over |

### 4. Why this reproduces the observed timing

`_generate_reference` writes every action first and then calls `manager.checkpoint_run`. At hosted-runner throughput the write phase reaches ~143k actions in roughly 15-25 minutes, which matches the observed failure times (18m19s, 20m48s, 26m04s). The checkpoint is the first operation that can fail, and it fails immediately.

### 5. Why earlier million runs passed

The completed million runs used the `matched` workload: 500,000 pairs with 500,000 fills, so filled orders leave the book and the live state stays small. `resting` keeps every order open, so live state grows with the full action count. This is the first million-scale attempt at `resting`.

## The same limit applies to the candidate arms

`_run_online_arm` also calls `manager.checkpoint_run`, so both V14 arms hit the same budget at 1M `resting`. Recovery replays the journal (`recover_hybrid`), so a missing checkpoint does not invalidate an arm; the code therefore records `checkpoint_skipped` there too.

**Correction (2026-12-09):** this section previously said the Lab arm "keeps its own compact checkpoint codec and is unaffected in principle". The million pilot contradicts that. Both arms reported `checkpoint_skipped: "state_exceeds_budget"` at 1,000,000 actions:

```
v14-default  {'checkpoint_layout': 'default',                  'checkpoint_seconds': None, 'checkpoint_skipped': 'state_exceeds_budget'}
v14-lab      {'checkpoint_layout': 'lab-reservation-history-v1', 'checkpoint_seconds': None, 'checkpoint_skipped': 'state_exceeds_budget'}
```

So at that scale the reservation-history layout did **not** demonstrate that it fits the budget. Its advantage is measured at 100k (it clears the 80% family screen in 20 of 20 groups) and is unproven at 1M, where neither layout retained a checkpoint.

## Options

| Option | What changes | Cost / risk |
|---|---|---|
| **A. Raise `MAX_CHECKPOINT_BYTES`** | one constant | The constant also bounds the restore decompression window. A 467 MB JSON state materialises into Python objects several times larger than the blob, so the 1 GB RSS gate and the restore-memory gate would fail next. Rejected: it moves the failure instead of removing it |
| **B. Skip the full-state checkpoint in the V8 reference for oversized workloads** | `_generate_reference` records `checkpoint_seconds = null` plus an explicit reason instead of calling `checkpoint_run` when the projected state exceeds the budget | Cheap and honest. The V8 file family gets *smaller*, which makes the 20% candidate gate stricter, not looser. Requires a new 100k screen because `online_storage_certification.py` is inside the certified boundary |
| **C. Certify only workloads whose live state fits the budget** | matrix policy | Drops `resting` (and `multi`) from million scale. Contradicts the current matrix definition; must be an explicit product decision, not a silent exclusion |
| **D. Use the compact layout for the reference** | changes what V8 means | V8 must stay the compatibility reference; relabelling it invalidates the comparison |

## Recommendation

Take **B**, and record the measured limit as a property of the default layout:

- The V8 reference still writes every action and still measures write throughput, file family and independent state equality.
- Where the projected checkpoint exceeds the budget, it reports `checkpoint_skipped: "state_exceeds_budget"` with the projected size instead of aborting the run. Nothing is silently dropped: the report says exactly what was not measured and why.
- The million matrix then proceeds, and the `resting` cell carries a documented statement that neither layout retained a checkpoint at 1M within the 64 MiB budget. The Lab layout is the better writer wherever a checkpoint does fit (100k), and that advantage is not yet demonstrated at 1M.

This does not relax durability, evidence or resource gates. It stops a format limit from being reported as an unexplained worker crash.

## Local confirmation

The 300k `resting` reproduction (`D:iuser\_mwlab\genv8-300k`, same Windows code path) wrote every action, deferred its automatic checkpoint with the warning `automatic checkpoint deferred`, and then failed at the explicit checkpoint:

```
File "src\marketworld
uns\checkpoint.py", line 1137, in _checkpoint_json_size
    raise CheckpointError(
        "checkpoint exceeds the uncompressed size budget"
    )
marketworld.runs.checkpoint.CheckpointError: checkpoint exceeds the uncompressed size budget
```

`_maybe_checkpoint_after_advance` treats a `CheckpointError` as a deferrable condition and only logs it, so the automatic path is silent apart from that warning. The explicit `manager.checkpoint_run` in `_generate_reference` propagates it, `_worker` catches it as `BaseException`, writes the sanitised failure record (`OtherError`) and exits 1. In CI the worker's stderr is `subprocess.DEVNULL`, so the warning and the traceback never reach the log.

The chain is therefore closed end to end: 100k passes, 300k fails at the checkpoint, 1M cannot get past it, and the only visible symptom in CI is an opaque `OtherError`.

## What this document must not be cited for

- **Not for a checkpoint-memory claim.** A later local A/B compared peak RSS with
  and without automatic checkpoints at 25k actions and saw no difference
  (91.7 MB vs 92.0 MB). That comparison is worthless: the profiler harness used
  there never calls `checkpoint_run` (it only runs `checkpoint_wal("PASSIVE")`),
  so both arms did the same work. See `docs/V14-MILLION-PILOT-RESULT.md`.
- **Not for a Lab advantage at million scale.** At 1M both layouts skipped the
  checkpoint; the 100k screen is where the Lab advantage is measured, and 100k is
  one tenth of the certified action count.
