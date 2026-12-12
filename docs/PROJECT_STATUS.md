# MarketWorld project status and delivery gates

**Updated:** 2026-12-13 (Asia/Shanghai)
Only Windows is in scope for P1–P5 as of 2026-12-13. Other platforms are deferred.

Paused at user request after [Windows 100k](windows-100k-48988017560.csv).
The new million pilot on 1f235a7 is pending. Recheck artifact availability
before dispatch. Windows quality passed on product code 516fd0a.

**Integration branch:** `work/product-integration`

The [Windows portable ZIP](windows-portable.md) now launches verified trials via Start.cmd.
The bundled 30-session workload took 142.33 s on local Windows with identical
results to the development run. Clean offline system acceptance remains open.

The [private seed workflow](scenario-events.md#private-seed-splits) locks the
batch before execution. Windows scored all eight example trials after fixing
interpreter selection. This covers trusted subprocesses only. Independent
external participant acceptance and OS isolation remain open.

The [compact backend recovery update](COMPACT-BACKEND-INTEGRATION.md) covers
order-history fingerprints and restoring compact books. Five small V14
workloads passed independent recovery on Windows. The million-action memory
gate remains open.

## Current acceptance work

The compact recovery and checkpoint capacity changes require a fresh Windows
100k screen before a new million-action pilot. The targeted suite passed 300
tests locally. See the [measurement notes](NEXT_STAGE_BASELINE.md) and
[long-term acceptance criteria](NEXT_STAGE_MASTER_PLAN.md). The earlier pilot
still fails its RSS gate. Product and certification branches remain separate.

The [control service](CONTROL-PLANE.md) now supports authenticated loopback
access, sampled worker limits, action receipts, startup recovery and scores
recomputed from the completed market database. Its first two-worker Windows
smoke test isolated a timeout and verified all five metrics for both
participants. This leaves hard quotas and in-process worker resume outside the
verified scope.

## Earlier Windows certification runs

**Active engine source for focused run:** `d4a303429515f266582ce3c47dac844ac6ef668a`  
**Windows-only acceptance workflow code:** `3312d38e31531bcae2211f1690a33ef3524c578f`  
**Platform policy:** Windows is the sole quality and acceptance target.
**Native-path full-screen measured code SHA:** `70de7579a2fedd5b3bef7f836017ebf261bae770`  
**Native-path full-screen workflow SHA:** `5e1af0a3c05a1c340e619da7a9d5437b1cb42a16`  
**Native-path full-screen request:** `V14-LAYOUT-WINDOWS-FULL-100K-20261208-02` (run 48095947879)
**Million-action pilot:** run 48135936271 at certification commit `a3877db` - failed the memory gate

## Executive status

MarketWorld has a runnable, trusted-local V10 Backend Preview for one experiment. It is not yet a complete Benchmark product. The native opt-in V14 Lab checkpoint path passed the complete Windows-only 100k screen (20 configurations x 2 repetitions) on 2026-12-08, and the pinned million-action pilot has since run to completion exactly once.

The pilot is a **failed** gate, and the failure is informative: at a million resting actions the certification needs 1.42 GiB just to replay and hold the state, against a 1 GiB budget. Every size, correctness and durability gate passes (83.84% file-family reduction, exact independent recovery, verified chains). The remaining nineteen matrix batches are **paused** because they would reproduce the same memory failure twenty times. No format has been promoted.

Do not report one overall completion percentage. The milestones below are independent acceptance gates.


## Million-action pilot result (2026-12-08)

Run 48135936271, `resting` / `long` / `zstd-5`, 1,000,000 durable actions, both
repetitions, Windows. **17 of 20 acceptance gates pass**; the three that fail are
all the memory gate (`*_peak_rss_le_1gb`).

| Stage | peak RSS | gate |
|---|---:|---|
| generate-v8 | 2,388,090,880 | - |
| online-v14-default | 2,656,497,664 | fail |
| online-v14-lab | 2,775,080,960 | fail |
| verify-v14-default | 1,527,656,448 | - |
| verify-v14-lab | 1,521,717,248 | - |

Passing: file family 90,460,160 B against a 559,611,904 B V8 source (83.84%
reduction), sampled workspace 856,759,832 B, exact independent state match on
both layouts, hash chains verified, evidence equivalence, unchanged sources.

The `verify-*` rows matter most: they replay the journal and hold the state with
nothing being written, and they peak at 1.42 GiB. That is a floor for the current
state representation, so a 1 GiB budget cannot be met at a million resting
actions by tuning transient allocations. Details and the three candidate ways
forward: `docs/V14-MILLION-PILOT-RESULT.md`.

## What is blocked, and on what

The nineteen remaining batches need a decision about the memory gate before they
are worth dispatching. The options are: reduce resident state per action by about
1.4x, re-scope the memory gate to a smaller action count in writing, or limit the
1M batches to workloads that do not hold a million resting orders. Loosening the
threshold is not among them.

## Decode the version names

| Name | What it refers to | Current role |
|---|---|---|
| V10 | Current local Preview / hybrid runtime path | Active local single-run backend |
| V14 | K-way single-run locator candidate | Storage candidate, not promoted |
| V16 | Single-run row-locator candidate | Storage candidate, not promoted |
| `lab-reservation-history-v1` | Reservation-history checkpoint codec/layout | Opt-in checkpoint representation used with the V14 candidate |

**V14 Lab is not a complete independent engine.** It combines the V14 locator candidate with a different checkpoint representation. It does not by itself replace the API gateway, run lifecycle, transaction layer, journal, recovery pipeline, or Preview product.

## Platform acceptance policy

- Windows is the primary platform for local usage, storage benchmarking, and release acceptance.
- V14 focused and full checkpoint-layout screens now generate Windows-only matrices and validate Windows-only aggregates.
- Run the general quality suite on Windows only.
- GitHub Windows Server 2025 timings describe the hosted CI environment. They are not measurements of the user's local PC or a substitute for a local hardware benchmark.

## What works today

- Local V10 Backend Preview can execute one trusted experiment through loopback HTTP.
- Two independent participant clients can submit/cancel orders through the public participant API.
- SQLite persistence, durable receipts, hash-chained evidence, independent recovery and service restart comparison are implemented.
- Installed-package Preview Demo and recovery checks pass on Ubuntu and Windows.
- `RunManager` now accepts an explicit `checkpoint_layout`; the reservation-history codec is selected through the normal encoder and decoded by its persisted format identifier.
- Recovery preserves historical seen-order IDs by reconstructing them from the verified timeline prefix; cancelled IDs are not inferred only from currently live orders.
- V14 certification uses the explicit layout API rather than worker-local function monkeypatching.

## Acceptance status

| Milestone | Status | Evidence / remaining gate |
|---|---|---|
| Trusted local single-run Preview | **Passed for current Preview scope** | Quality CI and installed Demo/recovery on both platforms |
| Native opt-in V14 Lab codec path | **Integrated** | PR #8 merged; current Windows-prioritized Quality CI #47779141386 passed on Windows and Ubuntu; Windows 1,135 passed, 47 skipped |
| Historical V14 Lab 100k screen | **Passed on old source SHA** | Run #47594940234; 40/40 groups met the 80% file-family target; not evidence for the new native path |
| Native-path focused 100k comparison | **Passed** | Run #47774596609; all six cells passed, including all three Windows workloads. Long Cancel: Lab 13.09% smaller than Default; Long Mixed: 26.61% smaller. Semantic and independent recovery passed |
| Native-path full 100k matrix | **Passed** | Run #47784325089; Windows-only, 20 fixed cases × 2 repeats, 40 paired comparisons and 80 raw certifications. Lab cleared the 80% V8 file-family screen in 20/20 groups; Default in 13/20. All 80 retained semantic equivalence, independent state match and unchanged source bytes |
| Million-action V14 Lab pilot | **Blocker found and fixed; re-screening** | Root cause: `MAX_CHECKPOINT_BYTES` (64 MiB) versus 467.6 bytes of checkpoint JSON per durable action, measured from the 100k run. The first failing count is 143,521 actions, so the `resting` V8 reference aborted at its explicit checkpoint; `CheckpointError` is not in the safe-failure allowlist and the worker's stderr is discarded, which is why CI only showed `OtherError`. Fix `9413e21` records `checkpoint_skipped: state_exceeds_budget` instead of aborting, without touching durability, evidence or resource gates. A new Windows 100k screen was requested at that SHA (`V14-LAYOUT-WINDOWS-FULL-100K-20261208-01`); the million pilot cannot be re-pinned until it completes |
| Final V14/V16 storage decision | **Open** | Compare correctness, file family, write/seal, P95/P99, RSS, workspace and independent recovery |
| V14/V16 integration into the user-facing Preview | **Not delivered** | Current Preview still uses V10; requires a separately reviewed runtime integration |
| Multi-run Benchmark product | **Not delivered** | Run registry/scheduling, SDK, scoring, leaderboard and resource isolation remain |
| Public untrusted-Agent hosting | **Not ready** | OS sandbox, hard quotas, remote security model and adversarial validation absent |

## Storage and performance interpretation

- The native-path 100k screen passed 20/20 Lab groups against the 80% V8 file-family threshold; Default passed 13/20. This is a screening result, not a million-scale certification.
- Across 40 paired observations Lab's file family was smaller in every pair; the equal-weight mean relative reduction was 15.6% and the median was 10.9%. The effect is concentrated in long-ID workloads; short-ID improvements are smaller.
- Write throughput showed no robust advantage (median paired relative change approximately zero). Recovery was broadly similar; the small two-repeat sample does not support a stable ranking.
- RSS and workspace generally trend lower for Lab, but their cross-workload variation is substantial. Keep per-configuration values and do not pool them as IID observations.
- No claim of a material recovery speedup is accepted without same-SHA, same-workload, end-to-end A/B evidence.
- Do not lower durability, evidence checks, memory/workspace gates, or recovery verification to make a candidate pass.

## Current workstream

1. The native-path Windows-only full 100k screen passed all 20 configurations and generated an immutable aggregate artifact. Its run ID, source SHA, workflow SHA, summary SHA256 and artifact digest are now the pinned prerequisite for million certification.
2. Complete the million certifier's proof-chain update and rerun the Windows quality suite. The validator must check the exact artifact ID/digest, the JSON summary SHA256, all 20 case identities, both repetitions, 80 semantic/state/source-integrity checks and the 13/20 Default versus 20/20 Lab screen counts.
3. Run the million-action Windows Pilot (long IDs, resting workload, Zstd 5, Default versus Lab, two repetitions). Do not start the full 20-cell million matrix until the pilot passes.
4. Review the pilot's run-level CV, MAD, IQR and paired-bootstrap output as exploratory evidence only; two independent repeats do not establish a stable ranking.
5. Decide whether V14 Lab should be promoted, retained as a specialized layout, or rejected. Promotion requires correctness, independent recovery, failure handling, resource ceilings and repeatability—not just smaller files.
6. Only after the storage decision, integrate the selected engine path into the user-facing Preview and then resume multi-run product work.

## Engineering rules

- Keep `main` untouched until an explicit release decision.
- Keep storage experiments on a pinned code SHA and immutable request marker.
- Use Windows only for storage acceptance and product validation.
- Separate candidate screening, scale certification, format promotion and product release.
- Keep the default format unchanged until promotion gates pass.
- Do not add new profiler/observability frameworks while the storage acceptance path is active.
- Every development cycle must produce code or a measured acceptance result; reports alone do not count as implementation progress.
- Preserve the user's local D-drive workspace; remote GitHub changes do not imply local synchronization.

## Source links

- [PR #8 — Native checkpoint layout selection](https://github.com/111ignore6/marketworld/pull/8)
- [Quality CI #47772835322](https://github.com/111ignore6/marketworld/actions/runs/47772835322)
- [Windows-prioritized Quality CI #47779141386](https://github.com/111ignore6/marketworld/actions/runs/47779141386)
- [Native-path focused 100k comparison #47774596609](https://github.com/111ignore6/marketworld/actions/runs/47774596609)
- [Previous V14 Lab full 100k screen #47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234)  
- [Native-path full Windows 100k screen #47784325089](https://github.com/111ignore6/marketworld/actions/runs/47784325089)  
- [Million statistical summary PR #9](https://github.com/111ignore6/marketworld/pull/9)
- [Backend release readiness](BACKEND_RELEASE_READINESS.md)
- [Checkpoint layout selection](checkpoint-layout-selection.md)
- [Next-stage baseline](NEXT_STAGE_BASELINE.md)

## Portable preview

Build from a clean Windows CPython installation with uv on PATH using
`python tools/build_windows.py --output MarketWorld.zip`. Add `--offline`
when the required wheels and build tools are cached. The ZIP includes
[operator instructions](windows-portable.md). Run
`./tools/test_windows.ps1 -Archive MarketWorld.zip` in PowerShell.
This developer preview does not pin the full dependency set. Review
redistribution notices and verify on a disconnected clean host before release.

The Windows supervisor now owns its worker tree via Job Objects. Local
forced exit while paused passed interruption and audit checks. The separate
compact ledger restoration candidate reduces traced allocations and retains
a measured recovery slowdown. See [baseline](NEXT_STAGE_BASELINE.md).

The [30-session V10 measurement](NEXT_STAGE_BASELINE.md#2026-12-12--thirty-session-v10-http-measurement)
took 228 seconds for a two-agent synthetic market including recovery.
Production throughput, external model latency and the million-action
storage gates remain separate questions.

The [complete Windows screen](windows-100k-48928463053.csv) met the
space threshold in all 20 lab configurations. The raw chain head differs
under the alternative checkpoint encoding. The million pilot is separate.
[Integration quality](https://github.com/111ignore6/marketworld/actions/runs/48934241070)
passed Windows and Ubuntu at ebc1462 including the portable smoke.

[Million pilot 48966282445](https://github.com/111ignore6/marketworld/actions/runs/48966282445)
passed the paired Windows long resting zstd-5 gates. The full matrix has
started on 2d10d91. No storage default or main branch change.

The first two million batches failed on checkpoint scheduling, result
projection and workspace. See [the failed measurements](NEXT_STAGE_BASELINE.md#2026-12-12--first-matrix-failures-at-2d10d91).
A new screen at 3626380 supersedes that matrix for further certification.

[Portable operator instructions](windows-portable.md) cover offline backup,
restore and the self-contained HTML report. The report reads the recovered
database and independently checks equity metrics. The control service now
exposes live usage and the latest recorded resources through its OpenAPI.
