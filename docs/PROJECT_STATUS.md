# MarketWorld project status and delivery gates

**Updated:** 2026-12-07 (Asia/Shanghai)  
**Integration branch:** `work/next-stage-observatory`  
**Active engine source for focused run:** `d4a303429515f266582ce3c47dac844ac6ef668a`  
**Windows-only acceptance workflow code:** `3312d38e31531bcae2211f1690a33ef3524c578f`  
**Platform policy:** Windows is the mandatory acceptance target. V14 focused/full storage screens are Windows-only; Linux remains secondary compatibility coverage in the general quality suite.  
**Current focused-screen request commit:** `8b750c1a5525cc0a639563f06687fe23fa4983b2`

## Executive status

MarketWorld has a runnable, trusted-local V10 Backend Preview for one experiment. It is not yet a complete Benchmark product. The project has useful storage candidates and a native opt-in V14 Lab checkpoint codec, but the new native path still needs fresh 100k evidence and a million-action pilot before any format promotion.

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
| Native-path focused 100k comparison | **Running** | Run #47774596609; Windows Long Cancel and Long Mixed passed 2 × 100k repetitions each; Short Resting is running. Lab is 13.09% smaller in Long Cancel and 26.61% smaller in Long Mixed than Default, with semantic and independent recovery passing |
| Native-path full 100k matrix | **Not started** | 20 fixed cases × 2 repeats on Windows only; workflow and aggregate validation now support the Windows-only matrix |
| Million-action V14 Lab pilot | **Not certified** | Must use the new full-screen proof and current code SHA |
| Final V14/V16 storage decision | **Open** | Compare correctness, file family, write/seal, P95/P99, RSS, workspace and independent recovery |
| V14/V16 integration into the user-facing Preview | **Not delivered** | Current Preview still uses V10; requires a separately reviewed runtime integration |
| Multi-run Benchmark product | **Not delivered** | Run registry/scheduling, SDK, scoring, leaderboard and resource isolation remain |
| Public untrusted-Agent hosting | **Not ready** | OS sandbox, hard quotas, remote security model and adversarial validation absent |

## Storage and performance interpretation

- The 100k Lab 40/40 result is a screening result, not a million-scale certification.
- V14 and V16 trade storage size against throughput; the prior 40-group comparison had only two repetitions per group. Treat its medians as descriptive, not as a stable statistical ranking.
- The recent HTTP observation and SQLite stage-profile experiments help locate costs, but their small sample counts do not justify broad throughput claims.
- No claim of a material recovery speedup is accepted without same-SHA, same-workload, end-to-end A/B evidence.
- Do not lower durability, evidence checks, memory/workspace gates, or recovery verification to make a candidate pass.

## Current workstream

1. Finish the native-path focused Windows 100k comparison. The already-running six-cell request was created before the Windows-only routing change, so it remains cross-platform; use its Windows results as the primary gate.
2. If the focused Windows cases pass, restore the one-time focused request marker to its pre-run content, then launch the complete 20-case × 2-repeat Windows-only 100k layout screen on the exact current code SHA.
3. Pin the new full-screen run ID, request ID, benchmark source SHA, workflow SHA and summary SHA256 in the million certifier; update its platform-count contract to Windows-only before any million run.
4. Run the million-action Windows Pilot (long IDs, resting workload, Zstd 5, default versus Lab, two repeats). Do not start the full 20-cell million matrix until the pilot passes.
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
- [Backend release readiness](BACKEND_RELEASE_READINESS.md)
- [Checkpoint layout selection](checkpoint-layout-selection.md)
- [Next-stage baseline](NEXT_STAGE_BASELINE.md)
