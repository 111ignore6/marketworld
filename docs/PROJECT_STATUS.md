# MarketWorld project status and delivery gates

**Updated:** 2026-12-07 (Asia/Shanghai)  
**Integration branch:** `work/next-stage-observatory`  
**Active engine source for focused run:** `d4a303429515f266582ce3c47dac844ac6ef668a`  
**Windows-only acceptance workflow code:** `3312d38e31531bcae2211f1690a33ef3524c578f`  
**Platform policy:** Windows is the mandatory acceptance target. V14 focused/full storage screens are Windows-only; Linux remains secondary compatibility coverage in the general quality suite.  
**Native-path full-screen measured code SHA:** `53a8d68db6439c9acf190673758ed698596e6011`  
**Native-path full-screen workflow SHA:** `b2e113ad78f4f7d09ba8f652ec3fdc5c1b6ecd82`  
**Native-path full-screen request:** `V14-LAYOUT-WINDOWS-FULL-100K-20261207-02`

## Executive status

MarketWorld has a runnable, trusted-local V10 Backend Preview for one experiment. It is not yet a complete Benchmark product. The native opt-in V14 Lab checkpoint path has now passed the complete Windows-only 100k screen (20 configurations × 2 repetitions). A pinned million-action pilot is the next storage acceptance gate; no format has been promoted.

Do not report one overall completion percentage. The milestones below are independent acceptance gates.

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
- The general quality suite still checks Linux as secondary compatibility coverage; Linux-only failures do not block Windows-focused milestones unless they reveal a shared correctness issue.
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
2. Complete the million certifier's proof-chain update and rerun the Windows/Ubuntu quality suite. The validator must check the exact artifact ID/digest, the JSON summary SHA256, all 20 case identities, both repetitions, 80 semantic/state/source-integrity checks and the 13/20 Default versus 20/20 Lab screen counts.
3. Run the million-action Windows Pilot (long IDs, resting workload, Zstd 5, Default versus Lab, two repetitions). Do not start the full 20-cell million matrix until the pilot passes.
4. Review the pilot's run-level CV, MAD, IQR and paired-bootstrap output as exploratory evidence only; two independent repeats do not establish a stable ranking.
5. Decide whether V14 Lab should be promoted, retained as a specialized layout, or rejected. Promotion requires correctness, independent recovery, failure handling, resource ceilings and repeatability—not just smaller files.
6. Only after the storage decision, integrate the selected engine path into the user-facing Preview and then resume multi-run product work.

## Engineering rules

- Keep `main` untouched until an explicit release decision.
- Keep storage experiments on a pinned code SHA and immutable request marker.
- Treat Windows as the mandatory storage acceptance platform; Linux is secondary compatibility coverage.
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
