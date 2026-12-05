# MarketWorld — integrated engineering status

**Latest audit (2026-12-05):** use the [next-stage baseline report](NEXT_STAGE_BASELINE.md) as the current source of truth. `work/next-stage-observatory` is pushed at `0f942603`; its statistical analysis CLIs and restore-allocation change pass dual-platform quality CI [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926), including 853 passed / 46 skipped on each OS, mypy, wheel install and Preview Demo recovery. The first push [#475087](https://github.com/111ignore6/marketworld/actions/runs/47508783157) failed at mypy on a return-type issue and did not run tests; the type-only fix is in `0f94260`. Historical run #14 (`874067fa`) has 40 cells with two repeats each; run #17 (`ed054af9`) scheduled 20 matrix jobs, but 18 skipped benchmark steps and only Linux/Windows long-ID/resting jobs actually ran. Neither run is current-code or million-scale certification. V14/V16 remain candidates, with known 80% file-family misses. PR #6 is still Draft against `work/timeline-layout-lab` (559 commits, 379 files); `work/storage-next` is 917 commits ahead of `main`. The frontend still cannot create or start experiments, and the Preview lacks public isolation and a multi-run control plane. This branch does not change `main`, merge PR #6, or modify the separate dirty local workspace.

**Earlier audit snapshot (2026-12-04 14:12 UTC; superseded):** [verified repository, CI, storage and product status](marketworld-state-audit-2026-12-04.md). V8 is the compatibility/correctness reference; V10 is the normal CLI/HTTP backend on `work/storage-next`, without release certification. The repeated 100k weak-cell checkpoint candidate produces 18,550,784 B on both OSes (74.33% below V8, still missing the 80% gate by 4.10 MB); semantic evidence, candidate-chain verification and independent state recovery pass. The reverse-order default comparison [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576) succeeded on Linux/Windows. Timings vary widely even for unchanged V16, so performance ranking remains unproven. Current-head full matrix [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) is queued; old runs [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) and [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) still have active/queued cells. Quality for the code head `70a1fae` passes on Linux/Windows; current-head quality runs [47351569822](https://github.com/111ignore6/marketworld/actions/runs/47351569822) and [47351581175](https://github.com/111ignore6/marketworld/actions/runs/47351581175) are in progress. PR #6 remains draft and unmerged. V14/V16 and the checkpoint codec remain experimental; no complete finalist million certification exists.

Historical entries below retain their original dates and measurements. Read the audit above for current status; older descriptions of V8 as the active branch default do not override the current `work/storage-next` route.

Scope: work/storage-next; no automatic main merge or production migration. This is an engineering readiness assessment, not a percentage-complete estimate. "Implemented" does not mean production certification.

| Area | Current state | Remaining gate |
|---|---|---|
| Multi-instrument matching/accounting | Core implemented and regression tested | More heterogeneous workloads, realistic market behavior |
| Durable gateway, idempotency, identity | Core implemented | Operational hardening |
| V8 evidence/checkpoints/recovery | Compatibility and correctness reference; million-action state equality validated | Keep exact independent restore as a candidate acceptance gate |
| Cold archive and terminal reclaim | Validated, 1m cold archive 71.276 MB | Further cost and temporary disk reductions |
| V10 operator backend | Normal CLI/HTTP route on `work/storage-next`; no release promotion | Complete current multi-workload million matrix; V10 misses the 80% storage goal in completed cells |
| V14/V16 online candidates | 100k repeated cross-platform screen with 80 exact-recovery reports; 14/40 V14 and 24/40 V16 cells miss 80% goal; partial million matched evidence | A successful summary run on fixed workflow, then full finalist million coverage across workloads/platforms/IDs and resource gates |
| External HMAC/MMR and dictionary checkpoints | Isolated anchors and codecs; dictionary checkpoint remains a research-only candidate | Authenticate checkpoint lifecycle, token custody/interruption, full audit and independent restore before promotion |
| Scenario world | Versioned synthetic reference and quote windows | Information channels, richer shocks and calibrated behavior |
| External AI integration | HTTP and JSONL, process deadline | Private execution in JSONL, process-tree isolation, external state restrictions |
| Private order/fill visibility | HTTP exact order and cursor fill polling | JSONL integration; optional push |
| Batch experiments | Independent seeds/entrants, explicit failures and metric summaries | Resume, resource quotas, provenance, order balancing |
| Evaluation | Independent metric definitions and batch summaries | Official reproducibility and multi-dimensional leaderboard |
| Usability | CLI/examples/API | Download-and-run demo, reproducible experiments, SDK contract and end-to-end product validation |

## Verified resource baseline

First million run [46614923134](https://github.com/111ignore6/marketworld/actions/runs/46614923134), 1m durable actions = 500k fills, synthetic four-instrument matched workload. Full evidence/state equality, V8 331.878 MB, cold 71.276 MB, V9 147.444 MB, V10 132.981 MB. Gateway 4091/s; V8/V9/V10 recovery 88.54/129.05/137.40s; sampled lab peak 1.484 GB, max stage RSS 314.09 MB. Storage core gates passed, cold 70 MB stretch and performance targets missed. Linux only at this scale. [Second pinned run 46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125) quality and journal digest paired step passed; scale stage not complete as of this report. Direct V9 100k additional sampled build peak reduced ~79% on both platforms, final file ~6% larger. See performance-baseline.md for precise conditions.

Advanced cross-platform [46636101653](https://github.com/111ignore6/marketworld/actions/runs/46636101653) at 085b8fe: 342 passed/15 optional skips/1 warning on Linux and Windows, 4 scored batch trials. Gateway default [46636975661](https://github.com/111ignore6/marketworld/actions/runs/46636975661) at a529c6f: 339 passed/21 optional skips/1 warning. These counts refer to different dependency profiles and commits.

## Prioritized remaining work

1. Inspect the second million report, profile actual gateway transaction and recovery bottlenecks, keep original correctness gates.
2. Complete scenario information and private execution visibility through external protocol, bounded experiment lifecycle/resume and batch provenance.
3. Exercise externally anchored sync/seal under hard process interruption and key/token persistence failures; complete historical proof and 1m scale gates before any promotion.
4. Build formal independent-metric leaderboard, controlled scenario suite, paired seed comparisons and explicit failure accounting.
5. Certify end-to-end operator experience, real model/Harness integration, Windows million scale and actual target machine storage/latency.

No restriction on how contestants choose internally (model/Harness/tools/subagents); evaluation uses the common participant protocol. No Model vs Agent track. Keep independent metrics; optional composite only if explicitly documented. V8 is the compatibility/correctness reference; V10 is the normal development-branch CLI/HTTP backend, and its release/migration certification remains open. Neither process transport nor synthetic scenarios are formal fairness/security certification.

## Follow-up: externally anchored evidence candidate (2026-12-02)

The isolated V9/V10/V11 candidate can sync newly committed V8 suffixes and seal new prefixes using a caller-held HMAC-SHA256 token, then recover safely from a lost post-commit token response. The 100k-action, 16-round growth comparison applies to V9/V10; the new V11 runless-locator path has local suffix-sync/seal, token-retry and full-audit regression coverage, with cross-platform scale certification pending. The original V9/V10 path matched recovered state and passed the final full source audit; incremental rounds took 6.782 s vs 45.135 s for full sync/seal, and the anchored path including initial anchor and final audit took 17.908 s (2.52x lower wall time for the 16 full-path rounds). Final file lengths differed by 0.78%. Older anchored bytes still require periodic full audits; MMR inclusion proofs and key lifecycle are not implemented, and V8 remains authoritative. See [the iteration report](iteration-incremental-evidence-2026-12-02.md).

## Follow-up: information-aware world and history seek

cb1c7049/8242ecac adds opt-in JSONL v2 with separately scheduled synthetic messages and quote midpoint shocks, private execution feedback, optional information plan in batch and runnable example. Default quality 46638495054: 344 passed/21 optional skips/1 warning. V1 unchanged. Still one entrant per independent world; labels are not multi-entrant access-control certification, sidecar not an independently verified transcript. 5477ca83 adds verified contiguous catalog admission and primary-key historical seek in the offline read-only adapter; regression/measurement pending. Second million run 46636191125 remained in scale phase at last check; no new million-scale result.

## Follow-up: usable batch operator backend

Previous indexed-history and V2 information batch cross-platform run 46638711295 at 5477ca83 completed successfully, V1 and V2 each four scored trials on both platforms. This iteration adds trial-boundary batch recovery, read-only status and per-case independent metric comparisons. New operator catalog/result files are small control metadata, not duplicate market evidence; a crash leaves completed trial results reusable and uncommitted trial directories terminal-interrupted, not silently rerun. Plan/manifest/information fingerprints, saved result validation, cooperative exclusive lock and no raw argv persisted. It is not a mid-trial checkpoint of arbitrary AI, an authenticated remote operator API, power-loss certificate or trusted binary/environment attestation. Case rankings require complete scored cohorts; paired descriptive comparisons retain failure coverage. Default quality run [46641086558](https://github.com/111ignore6/marketworld/actions/runs/46641086558) at e8a46685: 351 passed /21 optional skips /1 warning, after fixing initial syntax/lint/type issues. Latest cross-platform integration run 46641086589 pending at handoff. Second million run 46636191125 still executing scale stage; no final new capacity/latency figures. V8 remains production authority. Next: complete lifecycle provenance/remote operator access, more realistic policies, online sealing and measured gateway/recovery optimization.

## Follow-up: gateway hot path and incremental sealing

Prior batch operator integration 46641086589 at e8a46685 succeeded on both platforms, 357 passed/15 optional skips/1 warning each. This iteration's fenced gateway append 947f58e0 cross-platform CI 46642358899 both 359 passed; same-run 20k three-pair throughput improved 2179.49->2526.73/s Linux and 4061.29->4126.28/s Windows, exact recovered state. Current million baseline remains first completed run; second pinned run still executing. Offline transactional V9/V10 incremental prefix extension and full precommit exact verification added; only same-head candidate, no live append/production switch; initial boundary/lint/type errors corrected, latest 100k specialized CI 46643246952 pending. Next step validate results and design append-compatible candidate transaction, then evidence-bounded incremental verification and native recovery profiling.

## Follow-up: second million complete, critical V10 regression fixed

Second million 46636191125 completed exact evidence/state match: V8 331.878MB, cold 71.284MB, V9 156.336MB, V10 139.284MB, gateway 3324.72/s, V8/V9/V10 recovery 49.28/68.04/1233.61s, V10 build 1041.28s, archive restore 89.08s, checkpoint 8.48s, total sampled lab peak 1.031GB, max stage RSS 284.94MB. V10 scale regression traced to repeated full index scan per 128-key batch on unanalysed SQLite; fixed join order 1bd46ec7, dual-platform 900k SQL-only benchmark 369 tests passed and 514x/580x substep speedup. Full third million 46703524748 underway; no end-to-end post-fix result. Incremental 100k comparison 46643246952 both 367 passed, extension modestly faster than rebuilding but retained file grows with 13.02MB free pages. Per-block reclaim candidate and paired profiler submitted. Offline committed suffix synchronization 2f876b2b passed default quality 366 tests, allows replica to follow source and extend sealed history, no live writer authority. V8 remains production storage. No main merge or real experiment data deletion.

## Follow-up: third million and independent write/seal loop

16c3c1e4 third million 46703524748 exact correctness complete: V10 build33.31s/recover47.10s, V9 28.69s/47.43s, V8 recover31.98s, checkpoint5.44s, archive restore56.39s, gateway4290/s, total sampled lab peak1.031GB, retained V10 139.293MB. V10 scale regression resolved end-to-end. Throughput/30s V10/1GB total lab gates remain unmet. 904680f4 per-block reclaim 46703789613 both378 passed; retained file ~17.7%/16.2% lower than delayed reclaim V9/V10; not universal time improvement. ce94fec7/979bd705/7548a1ef independent operator-managed hybrid writer + standalone seal, no source sync required; fully sealed head append, cross-tier exact idempotency, private fills, restart, rollback fault test. Default quality375 passed. Single-existing-run, separate offline seal, full verification, cooperative lock, FULL/DELETE, not production authority; independent cycle benchmark pending. V8 remains default. Prioritize production lifecycle and operational safety, crash testing and actual writer scale, not auto-migration.

## Follow-up: independent cycles and group commit

049061f7 independent writer cycles 46721434711 completed Linux/Windows 382 passed each; 16k actions per representation and final state equality. V8/V9/V10 retained4.575/2.781/2.744MB, FULL/DELETE matched transaction strategy. Per-action throughput only hundreds/s; group commit now addresses sync amortization without loosening durability. 72f7eb6f/f4c1c6ac/a1876afb adds explicit bounded 1..256 action group with post-commit receipts, atomic failure rollback and manager invalidation; hard process-exit regression submitted, 46728749222 paired group-size scale running, not yet full performance result. No physical power-loss certification or independent request scheduler. V8 remains default.


Group commit follow-up: a1876afb default 383 tests passed, 46728749222 both platforms 389 passed/15 optional skips/1 warning, including abrupt child exit before/after commit and recovered exact retries. Same-seed 4k-action samples three repeats, V10 FULL/DELETE group 1 ->256 throughput Linux986.97->5391.07/s, Windows944.48->9131.09/s. Group 128 Linux5121.81/s Windows8773.13/s; median p95 group ack25.99/15.59ms. No change in durability mode, all fingerprints/heads equal. No million independent write gate or automatic HTTP batching; V8 remains default.


## StorageLab foundation

Initial common six-table evidence import/read comparison implemented, with strict configured SQLite/PG/MySQL profiles and separate DuckDB analytical profile. S0/S1 10k/100k actions workflow launched; initial static lint/type issues corrected, full results pending. Native V10 build/recovery separate. Optional drivers only, no change in production engine or mandatory dependencies. [Design and acceptance contract](storage-lab.md).


## StorageLab S0/S1 results and embedded screening

dcb3c062 46732580328 both 10k/100k completed, 395 passed each; four normalized SQL engines exact six-table/point/aggregation and native V10 state. 100k SQLite/PG/MySQL/DuckDB initial events/s 57534/13587/16659/376, DuckDB aggregate2.657ms vs SQLite22.363ms; V10 native13.939MB vs V8 32.633MB. MySQL statistics not valid physical capacity rank. bcdd7ee6 multi-values 46733762389 both scales exact; DuckDB 100k 144.307s vs previous266.046s across different runners. c83c7b2a paired column-vector compare submitted; 737ec431 physical MySQL dir accounting. LMDB optional KV same bytes/index/head rollback: 46734280540 Ubuntu397 passed, 100k LMDB37678/s vs SQLite KV26211/s, 87.577MB vs52.982MB; Windows st_blocks mypy failure fixed130d4ff7 rerun46734828282 pending. No live backend adapter or production migration. See storage-lab.md.


## Follow-up: block policy, locality-aware queries, bit kernel

b20ddc95 dual-OS 100k block policy complete397 tests each; 256 Zstd ~4% larger and 3.7x/3.96x faster random lookup than1024; 4096 ~3.1% smaller and >4x slower lookup. Auto all Zstd, no default change. 04807ed0 explicit bounded batch identity query (admitted read snapshot, exact scalar collision checks, sorted locator hints) both400 tests, 544-query median3.695->.979s Linux/5.997->1.618s Windows, decode456->109. ea881ca7 chunk bit kernel both401 tests, exact bytes across all widths; small-width pack slower, c1b80cf4 dispatch retains original low-width pack and direct bytes8. Paired full 100k V10 fallback build/recovery experiment submitted9aa0fdd0. No new format/mandatory dependency/production promotion. See performance-baseline.md.


## Follow-up: local Windows baseline and column allocation profile

At `4544de7`, the selected Python 3.12 Windows environment passed Ruff, Mypy (85 source files) and 406 tests; 18 optional integrations were skipped and one upstream Starlette/HTTPX deprecation warning remains. The 100k V10 paired comparison recovered exact states and equal-sized files. Lazy integer selection reduced per-column peak traced Python allocations by 3.46x–7.87x, while end-to-end build/recovery times stayed within 1% locally. Windows process peak working set was about 90.5 MB for the complete comparison workspace. Detailed samples and limitations: [local handoff report](iteration-local-storage-validation-2026-12-02.md). V8 remains authoritative; incremental trusted-prefix verification is still unimplemented.

See [Storage Next locator range and historical authentication results](iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.
