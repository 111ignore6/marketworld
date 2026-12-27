# MarketWorld project status and delivery gates

**Updated:** 2026-12-27 (Asia/Shanghai)
Only Windows is in scope for P1–P5 as of 2026-12-13. Other platforms are deferred.

[Windows screen 49092073346](windows-100k-49092073346.csv) passed on 5941d58.
[Pilot 49110221214](https://github.com/111ignore6/marketworld/actions/runs/49110221214)
passed on ad196f6, including independent verification of both repetitions.
At pause, [3 of 20 batches verified](windows-million-ad196f6.csv). The two pending runs were later checked: [multi long](https://github.com/111ignore6/marketworld/actions/runs/49134930745) passed; [cancel long](https://github.com/111ignore6/marketworld/actions/runs/49139879606) failed only the Default file-family threshold in both repetitions (78.018% reduction; Lab 80.828%). Four paired batches passed, one failed, fifteen unrun. Pilot is not a matrix cell. The 21 remaining original ZIP artifacts were preserved and their SHA-256 verified separately; the exact pinned 100k artifact has expired. Do not combine sources or resume certification without verified proof. Earlier runs on 1f235a7 remain historical evidence.

**Integration baseline:** `work/product-integration`

**Windows product candidate:** `work/windows-control-host` (stacked on V14 product integration; not merged into main).

Do not report one overall completion percentage. The milestones below are independent acceptance gates.

The [Windows portable ZIP](windows-portable.md) now launches verified trials via Start.cmd.
The bundled 30-session workload took 142.33 s on local Windows with identical
results to the development run. Clean offline system acceptance remains open.

The [private seed workflow](scenario-events.md#private-seed-splits) locks the
batch before execution. Windows scored all eight example trials after fixing
interpreter selection. This covers trusted subprocesses only. Independent
external participant acceptance now has a [Linux trusted-subprocess pilot](entrant-acceptance-2026-12-27.md): two independent entrant scripts, six paired withheld seeds, 12/12 scored with verified recovery and declared artifact digests; Windows portable and OS isolation remain open.

The [compact backend recovery update](COMPACT-BACKEND-INTEGRATION.md) covers
order-history fingerprints and restoring compact books. Five small V14
workloads passed independent recovery on Windows. The million-action memory
gate remains open.

## Product backend continuation: typed batch control

`marketworld-control create-batch` and the authenticated batch registration API
bind a private plan commitment before queueing; the supervisor rechecks it and
uses a typed fixed-workspace batch command. The seed-free progress endpoint
exposes status for a future operator UI. A local Linux API/supervisor integration
ran both independent entrants across two shared seeds (four scored worlds),
verified authorization/idempotency, and rejected a changed plan before launch.
76 targeted regression tests passed, Ruff/Mypy and generated TypeScript strict
checking passed. Linux only development checks, Windows acceptance pending.
A further backend slice adds independent batch scoring through a seed-free typed
API/CLI, bound to the registered private catalog digest. Test runs include v1.1
and v2.1 worlds, fail closed for tampered trial/world/aggregate reports and catalog,
retain incomplete-cohort failures without ranking, and verify DB bytes unchanged
through replay. 77 targeted regression tests, Ruff/Mypy, generated TypeScript
strict checking passed in Linux development. Final Windows quality and clean
portable acceptance remain open; no other OS adaptation is a delivery target.

## Windows portable external entrant flow

The Windows ZIP now includes `Batch.cmd`, two independent example entrants,
and both scenario inputs. A fresh offline batch commits private seeds, queues
through the same typed supervisor, and independently replays eight worlds to
produce a seed-free score file. The Windows portable CI smoke exercises the
bundled interpreter with application-scoped network denial and checks database
hashes after a second read-only verification; hosted Windows evidence awaits
this commit's quality workflow. The local extracted-layout development check
passed along with 29 batch/score tests, Ruff and mypy. No external model inference
or claim of untrusted sandboxing. Full clean target-machine acceptance remains open.

## Product completion and default V14 Lab candidate

Windows portable PR #19 passed 1,462 tests and verified eight independent
entrant worlds, unchanged DB hashes and bundled-runtime outbound denial.
[CI evidence](https://github.com/111ignore6/marketworld/actions/runs/52090360224).
PR #20 takes the existing V14 k-way locator plus Lab checkpoint codec into
genesis creation, HTTP order/cancel and seal, external entrant worlds, scores,
restart and package backup/restore. Local HTTP acceptance: 212 receipts, 53
fills, exact recovered state; targeted tests and Windows CI run
[52092363356](https://github.com/111ignore6/marketworld/actions/runs/52092363356)
must be distinguished. The product branch adds one continuous authenticated
control host and makes V14 Lab the default for new CLI and schema-2 batch
experiments; existing databases and schema-1 commitments remain untouched.

The target is a trusted local Windows benchmark backend with installed/offline
package, full control lifecycle, proven participant protocol, honest failure
accounting, checked independent metrics and user-facing operational docs.
Remote untrusted hosting, OS sandboxing, actual model inference performance
and complete million-scale matrix are explicitly outside this release gate.
After Windows product correctness and delivery, revisit historical performance
boundaries and run product-scale evaluations under the same conditions; no
repeated engine rewrites or changed historical gates.

## Current acceptance work

The current screen covers 20 Windows configurations. Lab passed the space
gate in all 20, Default in 13. Both must meet the million-action gates.
The certification branch excludes the later product-only recovery experiments.
See [measurements](NEXT_STAGE_BASELINE.md) and [criteria](NEXT_STAGE_MASTER_PLAN.md).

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

## Certification history

The December 8 memory failure below was followed by a successful pilot
on 2d10d91 (48966282445). Long-ID matched and mixed subsequently failed
in batches 48976024604 and 48976019347. The changes to sealing and
checkpoint scheduling require a fresh pilot and all 20 batches.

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

## Matrix prerequisite

Require the new pilot to pass both Windows repetitions and aggregation.
Keep the original million-action workload and 1,000,000,000-byte limits.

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
| Million-action V14 Lab pilot | **Pilot passed** | Full matrix pending. See [pilot evidence](NEXT_STAGE_BASELINE.md). |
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
2. Check the pinned proof and Windows quality job on the certification commit. The validator must check the exact artifact ID/digest, the JSON summary SHA256, all 20 case identities, both repetitions, 80 semantic/state/source-integrity checks and the 13/20 Default versus 20/20 Lab screen counts.
3. Run the million-action Windows Pilot (long IDs, resting workload, Zstd 5, Default versus Lab, two repetitions). Do not start the full 20-cell million matrix until the pilot passes.
4. Review the pilot's run-level CV, MAD, IQR and paired-bootstrap output as exploratory evidence only; two independent repeats do not establish a stable ranking.
5. Decide whether V14 Lab should be promoted, retained as a specialized layout, or rejected. Promotion requires correctness, independent recovery, failure handling, resource ceilings and repeatability—not just smaller files.
6. Only after the storage decision, integrate the selected engine path into the user-facing Preview after completing the acceptance gates. Independent product work can continue.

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
