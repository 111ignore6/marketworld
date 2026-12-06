# Engineering roadmap

**Current priorities (updated 2026-12-06):** use the [next-stage baseline](NEXT_STAGE_BASELINE.md) as the current evidence source. The run #14 full 100k screen has now been reaggregated: 14/40 V14 and 24/40 V16 cells miss the 80% file-family goal; each cell has only two repeats, so the result screens candidates but cannot promote one. Run #17 adds one focused checkpoint profile, not a full repeated matrix. Statistical/resource-growth tools pass current-branch Windows/Linux quality CI [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926); the API now has opt-in bounded raw HTTP request observations, which still need runner integration and paired measurement-tax experiments. Do not start local high-scale runs while available RAM is about 1.9 GiB. V14/V16 and checkpoint-history remain experimental; no million-scale certification is complete. The Backend Preview still lacks frontend run creation/start and untrusted-process isolation. After those acceptance gaps are addressed, continue toward calibrated scenarios, reproducible experiment provenance, independent score reports and a runnable demo. Do not merge PR #6 or retarget it to `main` during this phase.

**Earlier roadmap snapshot (2026-12-04 14:12 UTC; superseded by the current phase audit).**

The dated milestones below retain their original acceptance snapshots. Use the current priorities below when older entries conflict.

## Earlier delivery priorities (2026-12-04 14:12 UTC; superseded)

1. **Finish Stage A storage certification.** Preserve the strict size, durability,
   exact recovery and resource gates. The V14/V16 100k run [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453)
   produced 80 exact-recovery reports, but its summary job failed because the
   clean runner lacked a source checkout and `PYTHONPATH`. Re-aggregating those
   artifacts locally found 14/40 V14 and 24/40 V16 cells below the 80% file-family
   goal. The summary job fix is in `7ff706f`. Run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705)
   still uses the old summary job, so it cannot qualify. Fixed full run
   [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899)
   is pending behind it; require all 20 matrix jobs and the aggregate to pass.
   Focused cross-platform runs [47342604178](https://github.com/111ignore6/marketworld/actions/runs/47342604178),
   [47344175272](https://github.com/111ignore6/marketworld/actions/runs/47344175272),
   and [47346416571](https://github.com/111ignore6/marketworld/actions/runs/47346416571)
   now repeat default and checkpoint-history layouts on Linux/Windows. The
   candidate V14 file family is stable at 18,550,784 B (74.33% below V8), or
   38.36% below default V14, but misses the 80% ceiling by 4.10 MB. Its full
   candidate chain, semantic evidence and independent state match pass. The
   reverse-order default run [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576)
   passed on Linux and Windows. The fixed complete 100k matrix
   has not passed its aggregate, so do not start finalist million certification.
   The earlier matched-only million run completed 4/8 cells and exceeded 1 GB
   workspace on long-ID Linux.
2. **Close recovery and architecture evidence.** Keep full independent audit;
   test checkpoint rotation/corruption/fallback; compare V14/V16 with the same
   workload source and report recovery, memory and file-family costs together.
   Do not promote dictionary checkpoints or candidate formats from isolated
   experiments.
3. **Move engineering capacity to the Benchmark product after storage gates.**
   Stabilize deterministic market/scenario and agent protocol contracts, then
   deliver isolated experiments, multi-dimensional evaluation and a runnable
   demo. Avoid adding UI before the backend and API contracts are stable.

`work/storage-next` is not `main`. PR #6 is a draft against `work/timeline-layout-lab`,
not a direct release pull request. Do not merge it or retarget it as a shortcut;
use the PR integration review and state-audit report to plan controlled delivery.

Priority order:
- [ ] Complete the Windows/Linux one-million matrix for short/long IDs, all
  five workload shapes and selected finalists; report failed size/resource gates.
- [ ] Resolve the 1 GB workspace and high peak-RSS findings without reducing
  durability, omitting evidence or weakening independent recovery.
- [ ] Finish checkpoint lifecycle and full-audit/anchored recovery comparison;
  retain SQLite as the authority unless experiments justify a change.
- [ ] After storage acceptance, consolidate to the smallest set of justified
  formats, then build the reproducible benchmark runner, agent SDK and scoring.

## Current delivery sequence
- [x] SN0: same-evidence row/column and codec comparison; 204 tests with optional codecs; 10k/20k action projections verified.
- [ ] SN1: complete production acceptance of the logical archive. Initial implementation delivered: frozen field schema, row/byte-bounded builder, full six-table archive, exact standalone restore, corruption and no-overwrite tests. Remaining: historical-format fixtures, full state fingerprint and fault-injection certification, large-scale and Windows validation, then explicitly integrate with reclamation.
- [ ] SN2: scale and efficiency certification; same-source Parquet/Vortex candidates, block sizes and codec levels, multi-tick/high-cardinality and 100k/1m workloads, Windows, peak RAM and disk.
- [ ] SN3: transactional sealing, unified reads and idempotency, crash injection, migration/rollback and controlled gateway/recovery A/B.
- [ ] SN4: promote only after full acceptance, deliver documented migration and compatibility path; continue market/scenario/evaluation development in parallel where independent.

The canonical specification is [Storage Next](storage-next.md).

## M0 — clean foundation
- [x] Private repository and package skeleton.
- [x] Integer-tick simulation clock.
- [x] Stable discrete-event kernel with event-limit time semantics.
- [x] Heap-backed price-time-priority order book with bounded stale-entry compaction.
- [x] CI and executable test certification.

## M1 — economic correctness
- [x] Account ledger in integer minor units.
- [x] Shared cash and inventory reservations across instrument books.
- [x] Order validation, cancellation, fees and settlement.
- [x] Balanced accounting journal and adversarial matching tests.
- [x] Columnar compact in-memory journal storage with lazy public record materialization.
- [x] Multi-instrument portfolio and cross-instrument overcommit tests.

## M2 — participant contract
- [x] Run-scoped identity and permission scopes.
- [x] Revision-bound, permission-filtered observations.
- [x] Typed actions and receipts.
- [x] Request fingerprint and idempotency semantics.
- [x] Versioned HTTP participant API.

## M3 — evidence and persistence
- [x] SQLite schema and versioned migration baseline.
- [x] Atomic database transaction for action, receipt, and normalized trade records.
- [x] Hash-chained run timeline.
- [x] Process-restart recovery by deterministic replay.
- [x] Plan-record-apply boundary for start, pause and resume; immutable start preflight.
- [x] Last-committed-prefix failure policy and quarantine of partially applied commands.
- [ ] Extend plan-record-apply to orders, cancellations, scenario application and clock advance.
- [x] Versioned JSON/zlib checkpoint export/import for complete run state.
- [x] Hash-anchored SQLite checkpoint marker and suffix-only simulation replay.
- [x] Corrupt checkpoint fallback to verified full replay; opaque callback refusal.
- [x] Bounded checkpoint blob retention (two newest) and fallback to the previous valid snapshot; preserve all timeline markers.
- [x] Offline `optimize-db` command for SQLite incremental page reclamation after checkpoint pruning.
- [x] Deterministic 1k/5k checkpoint profile comparing creation cost, snapshot size, full-chain verification, suffix replay and exact restored-state equivalence.
- [x] Configurable automatic checkpoint cadence at committed advance boundaries; no snapshot serialization directly in the order/cancel path; shared-lock contention remains possible.
- [x] Consuming JSON restore, one-blob checkpoint reads, and incremental JSON-to-zlib checkpoint encoding.
- [x] Durable checkpoint journal externalization: persist current ledger state plus an incremental digest; reconstruct historical postings from streamed registration and normalized trade evidence during restore.
- [x] Certify externalized-journal recovery with three 100k durable-action stress runs; exact state equality and repeatable startup improvement confirmed.
- [x] Certify 1m durable-action storage, memory and recovery on product baseline 272fade (profile v8).
- [ ] Repeat 1m certification on the V8 compatibility baseline and Storage Next after controlled throughput/recovery regression comparison.
- [x] Isolated-process recovery peak-RSS measurement and manually triggered long-cycle stress workflow.
- [x] Implement offline, whole-database ZIP archive/restore with checksum, SQLite integrity and normal replay validation; unit tests pass.
- [ ] Certify archive round trip at long-cycle scale and on Windows; add retention and external signature/anchor verification.
- [x] Certify 100k durable-action long-cycle profile on the current branch; the first 1m profile-v5 run measured a 6.28 MB uncompressed checkpoint, below the 64 MiB limit.
- [ ] Expand checkpoint profiles to resting-book-heavy, cancellation-heavy, multi-instrument and scenario-heavy workloads; repeat on Windows.
- [x] Streaming hash-chain verification and bounded-batch timeline replay.
- [x] On-demand historical receipt loading instead of recovery-time receipt caching.
- [x] Transactional expected-head write fencing and stale-manager quarantine.
- [ ] Multi-process run ownership and lease enforcement (fencing epoch, renewals, takeover).
- [x] Compare replayed full receipts, ordered fills, cancellation and advance results against durable evidence.
- [x] Preserve original registration order during replay.
- [x] Execute and certify replay fault-injection tests in a clean Python 3.12 environment (Python 3.12 CI: 141 passed, 1 dependency deprecation warning).
- [x] Transactional local timeline-head anchor and suffix truncation detection.
- [x] Durable receipt cache elimination and uncertain-write quarantine.
- [ ] Independently anchored exported run manifest.

## M4 — scenarios, valuation and evaluation
- [x] Seeded, domain-isolated RNG streams.
- [x] Initial versioned independent equity-curve metric calculator, connected to completed sampled runs.
- [ ] Versioned scenario manifests and declarative scenario packs.
- [x] Versioned typed event envelope and explicit handler registry.
- [x] Persistent event scheduling, dispatch and deterministic restart replay.
- [x] Instrument-level trading halt event with observable state and order enforcement.
- [ ] Explicit action-arbitration mode for concurrent participants.
- [x] Initial versioned price-unit and portfolio mark policy (not leaderboard-certified).
- [x] Optional fixed-cadence equity curves reconstructed from the verified run timeline.
- [ ] Certified valuation and independently verifiable equity export; manipulation resistance.
- [ ] Sampling resource certification and scalable multi-run memory budget.
- [ ] Scenario information asymmetry, source reliability and noisy reports.
- [ ] Manipulation, liquidity stress, regime changes and extreme-event families.
- [ ] Optional composite score and scenario-family robustness aggregation.

## M5 — benchmark operations
- [ ] Reproducible benchmark packs and participant protocol documentation.
- [ ] Reference participant clients / SDKs.
- [ ] Multi-dimensional leaderboard data contract.
- [x] Reproducible performance/storage profiler for matched-order gateway workloads.
- [x] Add deterministic smoke profiles for resting-book, cancellation and multi-instrument workloads; certify 10k resting/cancel/multi and 100k matched checkpoint/full-replay profiles. Larger shape-specific, scenario-heavy and Windows certification remain pending.
- [ ] Storage, memory, throughput and recovery certification.
- [ ] Documented reference performance run.

## Scope note

Read [AGENTS.md](../AGENTS.md) for the development handoff, invariants, Windows commands and acceptance criteria. Recent work requires executable verification before certification.

The current development phase is backend-only. No frontend or operator UI work is planned until the simulation, evidence, valuation and evaluation contracts are stable.

- [x] Per-run terminal archive export with source-head equality, isolated run restore and source preservation tests.
- [x] Offline dictionary-coded trade layout experiment; no production schema migration.
- [ ] Measure dictionary layout under larger and heterogeneous identifiers; certify whole-product effect before migration.
- [x] Implement explicit verified archive-based hot-store reclamation; 10k CI round trip passed, no automatic deletion.
- [ ] Certify Windows and million-action archive/reclamation, including staging peak disk.
- [x] Implement isolated timeline/trades/idempotency dictionary layout comparison with exact rows and repeated measurements; production migration remains pending.

## Storage Next — detailed implementation checklist
- [x] Typed row and adaptive column event-block prototype, bounded decode, block and stream checksums.
- [x] Optional Zstandard/LZ4 and stdlib Deflate comparison, exact evidence equality and corrupt/truncated stream tests.
- [x] Add opt-in versioned hashless archive/range blocks that reconstruct exact previous/event hashes and retain full logical digests.
- [x] Certify an offline million-action V11 candidate with hashless blocks and a single-run locator: 65,024,000 B versus 331,878,400 B for matched V8 (-80.4%), exact independent recovery and archive digests.
- [x] Certify Linux million-action V10-to-V11 full-prefix migration: 63,373,312 B / 331,911,168 B = 19.09% remaining (80.91% reduction), exact independent recovery, byte-identical retained V10 source, 460,451,840 B maximum stage RSS and 581,173,377 B sampled workspace peak.
- [x] Run 10k online V10/V11 locator A/B on Windows and Linux with exact state recovery; V11 saves 0.48% and seal/recovery timings stay within 1.4%.
- [ ] Compare 90% and 100% prefixes with and without VACUUM on the same million-action source; measure million-action online sealing before promotion.
- [ ] Certify codec/layout and block-size trade-offs on real multi-tick, heterogeneous and million-action sources; quantify CPU and peak RSS.
- [x] Probe packed-locator physical layout on a same-source 10k-action V11 copy: the experimental single-BLOB copy fell 10.53%; exact locator pairs/probes and SQLite integrity passed, but normal V11 recovery cannot read that layout.
- [x] Complete the million-row Windows/Linux packed-locator component comparison ([46998693336](https://github.com/111ignore6/marketworld/actions/runs/46998693336)) with exact rows/candidates, query latency and peak RSS. Packed bytes were 9,262,170 B; warm query medians were 11.605 ms vs SQLite 11.783 ms on Linux and 7.272 ms vs 13.969 ms on Windows. The separate 20k-action profile was slower with packed lookups, so no small-run promotion is justified.
- [x] Extend the existing HMAC/MMR API to create and fully audit V11/V12 snapshot anchors against matching V8 evidence; reject incremental V12 writer operations while the format remains read-only.
- [x] Certify end-to-end read-only V10→V12 migration and independent recovery at one million actions on Windows/Linux in [47003641250](https://github.com/111ignore6/marketworld/actions/runs/47003641250): V12 55,578,624 B versus matched V8 331,911,168 B (-83.25%), V12 7,794,688 B smaller than V11, exact state/evidence and unchanged sources; sampled workspace <607 MB and peak stage RSS <459 MB.
- [x] Certify V11/V12 external-anchor creation and full audit at million scale on Windows/Linux in [47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063): both formats fully audited 977 blocks against the matching V8 source; key/token scratch files were removed before artifact upload. V12 remains read-only; append, rollback and crash recovery are still required before considering the packed layout authoritative.
- [x] Compare a shared trained Zstandard dictionary and higher-ratio codecs against actual sealed timeline/trade payloads with exact round trips; net dictionary savings were ≤0.56%, while LZMA/Brotli CPU costs were excessive at this sample size, so the codec experiment was rejected. See `performance-baseline.md`.
- [ ] Meet the continuing 80% storage-reduction target for both online-writable million-action V10 and V11 candidates on Windows/Linux: each complete retained file family must be <=20% of the matched V8 source, with FULL durability and exact independent recovery. The fully sealed V10 candidate is 74.95% smaller but was direct-built; offline short-ID V11/V12 migration results (80.90%/83.25%) do not close this online gate. The long-ID v3 offline matrix [47023297536](https://github.com/111ignore6/marketworld/actions/runs/47023297536) improved V10/V11/V12 to 75.84%/79.16%/80.48%; V12 passed offline and remains read-only, while V11 missed by about 4.95 MB. The new online V10/V11/V13 profile uses balanced audited seals, incremental vacuum and independent V8 recovery; its million-action Windows/Linux results are pending. Include short and high-entropy identifiers, final bytes, peak WAL/workspace and post-append recovery.
- [ ] Certify writable segmented-locator schema 13 as an additional storage path: append packed binary-carry segments atomically with event sealing, preserve exact collision checks and complete recovery, and meet the same <=20% online file-family gate on Windows/Linux for short and high-entropy identifiers. Compare cumulative packed bytes written, seal latency, point/miss latency, recovery RSS/time, WAL and peak workspace; do not promote the HTTP gateway or relax V10/V11 gates until the full matrix passes.
- [ ] Promote the run-id-free locator as the normal V10 format only after million-scale online file-family, recovery, peak RSS/disk and Windows certification; keep schema 10 readable and migrate by explicit new-file copy.
- [ ] Complete isolated writable schema 16 acceptance. The alternating Windows 100k long-ID comparison is complete on identical V8 input and Zstd 5: V16 retains 13,500,416 B (79.83%), 112,231 B above the 80% file-family limit, with exact recovery. Same-source V14 8-way retained 12,644,352 B (81.11%) but wrote more slowly. Finish the Windows/Linux million-action comparison, then retain or reject V16 based on storage, append, full-recovery, resource, and fault-injection gates; review the migration contract before any promotion.
- [x] Exercise the run-id-free schema 11 locator through the existing V10 service, append/idempotency and prepared/direct online seal paths with exact independent recovery. The 10k hosted Linux/Windows A/B [46993967504](https://github.com/111ignore6/marketworld/actions/runs/46993967504) matched state and saved 0.48%; seal/recovery timing shifts stayed within 1.4%.
- [x] Add non-destructive `migrate-v11`: retain the V10 source, rewrite the locator in a new staged copy, vacuum, independently recover exact state, and refuse publication on mismatch. External schema-10 anchors require reissuance. The Windows/Linux million-scale migration matrix [46997582132](https://github.com/111ignore6/marketworld/actions/runs/46997582132) passed with byte-identical file sizes, exact independent recovery, <460.5 MB stage RSS and <581.2 MB sampled workspace.
- [x] Implement an isolated read-only V12 packed-locator migration, reader/recovery and V8 rehydration path with digest, dimension, collision, source-retention and failed-publication tests. The million-action Windows/Linux certification passed exact recovery and the 80% file-family gates. V12 is not a normal writable backend.
- [ ] Compare mature columnar formats and native SIMD alternatives with identical evidence and full metadata costs.
- [ ] Full independently recoverable archive and fault-injected transactional sealing protocol before any hot-store replacement.

- [x] Add optional Rust/PyO3 v1 bit-packing candidate, lazy Python encoding selection, differential tests and paired Linux/Windows CI.
- [x] Review dual-platform native block/locator results: 12k-action point probes improve 5.1–7.5× and recovery 1.6–1.7×; keep Rust optional because the larger engine gate still shows write/lifecycle regressions.
- [ ] Repeat native comparison on larger mixed/fill-heavy workloads and include RSS, packaging/install cost and end-to-end request latency before promotion.

- [x] Implement whole-block Rust column candidate, preserve reference bytes, remove redundant source budget pass, add three-way comparison and full archive/restore sample.
- [ ] Certify final Linux/Windows native results at million scale and choose a default only if measured end-to-end benefits justify packaging and maintenance.

- [x] Add single-pass stream checksum, bounded batched restore insertion, stage timings and failure/no-publication tests.
- [ ] Profile measured restoration stages and eliminate further redundant work only with equivalent verification; 100k/1m and peak resource acceptance remain pending.

- [x] Add recovery-detail timers, direct revision receipt decoding, replay principal reuse and narrowly scoped historical v4 verification compatibility.
- [ ] Certify paired old/new recovery timings and complete state equivalence; then profile matching/accounting and checkpoint prefix costs.

- [x] Verify actual historical v4 writer database migration and full archive recovery (200 actions, hashes unchanged).
- [x] Identify generic deepcopy hotspot and replace with typed detached snapshots; retain full preflight validations.
- [ ] Verify immediate-baseline paired restore gain, rejected/multifill workloads, large participant counts and scale; then investigate eliminating duplicated preflight calculation via verified delta commit.

- [x] Certify typed detached snapshots: paired recovery -29.68%, full state equality and 100k stress.
- [x] Validate prepared ledger commit (single calculation), multi-fill/fee/rejection/fencing tests and immediate-baseline recovery comparison (-5.50%, exact full state). Retain V8 persistence and full evidence checks.
- [ ] Read prepared-plan long-cycle artifact and certify fault injection/large heterogeneous workload; investigate order-book frontier and stale heap nodes with strict price-time differential tests.
- [ ] Advance benchmark scenario library and evaluation while storage migration is gated; do not confuse engineering microbenchmarks with product readiness.

- [x] Implement price-time frontier pruning and fixed-seed sorted-oracle differential tests; paired CI configured against d907ba4.
- [ ] Certify frontier tests and matched/resting/cancel/multi latency/recovery comparisons; inspect actual CI results.
- [x] Implement isolated full archive scale harness, independent journal-inclusive state comparison, sampled workspace peaks and workload CI matrix.
- [ ] Inspect actual 100k full archive/restore results, then certify 1m and Windows resource metrics; compare codecs and native/reference at equivalent scope.
- [ ] Extend scale sources to checkpoint-rich, high-participant, long-tick, rejection and multi-run workloads; design verified per-run .mwn reclaim before SN3 hot sealing.

- [x] Implement terminal-run .mwn archive, explicit format-aware transactional reclaim, exact typed evidence comparison and synthetic dual-copy reclamation profile.
- [ ] Certify rollback, nonterminal/schema/metadata rejection, actual physical page savings, independent backup restore and legacy regressions on Linux/Windows; do not use real data before acceptance.
- [ ] Improve per-run archive staging footprint and design online transactional sealed prefixes (SN3); no automatic evidence removal.

- [x] Implement SN3.0 bounded single-run range codec, atomic contiguous shadow catalog, source equality and fault injection tests, size/timing projection workflow.
- [ ] Certify actual shadow codec/catalog tests and compare measured footprint on both operating systems.
- [ ] Implement shared evidence reader across timeline/trades/idempotency/checkpoint anchors; add sealed receipt locator and schema/version fencing in isolated V9 candidate.
- [ ] Prove atomic hot-to-sealed migration with unchanged head/receipts/replay, crash recovery, exact state equivalence and verified physical savings before authoritative switch.

- [x] Implement isolated V9 copy transaction with sealed prefix, exact action locator, candidate hot-row removal, version fence and physical compaction.
- [x] Implement raw hybrid reader and offline verified V8 reconstruction bridge; add cross-boundary, rejected receipt, rollback and full digest/state comparison tests and profile.
- [ ] Inspect actual Linux/Windows hybrid CI and size/speed measurements; fix any failures and compare scales and block choices.
- [ ] Wire semantic recovery/receipt/hash/anchor access to a shared evidence interface; certify direct V9 replay and bounded incremental seal + append/fencing before considering production authority.

- [x] Implement strict reference scenario manifest and a deterministic scripted provider/taker runner through durable participant actions; ship a two-instrument halt/resume pack with independent metrics and restart tests.
- [ ] Certify reference pack and extend to external participant decision windows, background policy calibration, information channels and batch experiment orchestration.
- [x] Implement bounded empirical field entropy and actual codec-cost diagnostics; add isolated V9 bounded single-block decoded cache and direct point indexing with decode-call tests.
- [ ] Inspect reference/entropy and hybrid CI results; use measured entropy and real workload distributions to choose next codec/index experiments; benchmark point-read latency and memory before production promotion.
- [ ] Maintain three parallel delivery tracks (storage research and architecture, measured compute performance, complete backend functionality). No indefinite blocking of independent features by acceptance of other tracks.

- [x] Implement isolated single-entrant JSONL decision windows, strict round/revision-bound action batches, ordinary durable receipts, restart verification and standalone example client.
- [ ] Certify external protocol, add own-open-order/async fill visibility, wall-clock budget and failure policy, external process isolation and resumable decision controller.
- [x] Implement single-pass hybrid timeline/fill iterator and bounded FK-safe reconstruction batches, add exact-evidence paired scan profiler and decode-count regression.
- [ ] Inspect actual platform CI, certify direct semantic V9 replay and incremental sealing; measure end-to-end performance and compact exact action-index candidates separately. No new capacity reduction claimed for merged read path.

- [x] Retrieve actual 100k full archive, terminal-run reclaim, shadow/hybrid and reference-window CI; record exact measurements and limitations in performance-baseline.md.
- [x] Implement direct read-only V9 semantic recovery through original RunManager and shared hash verification; differential tests for all four shapes/checkpoints/receipts/corruption passed.
- [x] Implement V10 compact collision-checked locator alternative and paired short/long ID comparison; Windows/Linux specialized tests and initial measurements passed.
- [ ] Retest verified-row reuse and optimize direct replay's repeated scans/point-range search, measure large-scale and heterogeneous identifiers; keep V10 opt-in until latency/resource gates pass.
- [x] Implement persistent subprocess JSONL deadline, independent serial case/seed/entrant batch, explicit failure accounting and separate metric summaries; tests passed. Include executable reference example.
- [ ] Implement own-order and asynchronous-fill visibility, operator process-tree sandbox/quotas, resumable experiment control and fair comparison/leaderboard contract.
- [ ] Implement incremental single-database online sealing + authoritative append in isolated candidate; certify crash/rollback/old-new compatibility before switching V8.

- [x] Launch single-source million-action certification (e8a51855, run 46614923134): all V8/archived/V9/V10 state fingerprints, resource gates, exact action/fill counts. Quality passed, large job in progress; acceptance still open.
- [x] Verify post-duplicate-read fix in 10k paired benchmarks on Linux and Windows; V10 point cost now near V9, direct recovery still slower.
- [x] Implement bounded 128-key locator verification join with exact collision and hot duplicate checks; local isolated microbenchmark shows 2.60x verification throughput. Full project tests and end-to-end gains pending.
- [ ] Read actual million report and diagnose failed thresholds; repeat on optimized branch only after correctness. Distinguish retained file sizes from experimental peak disk, and actual online runtime from isolated candidates.

- [x] Batched locator verification cross-platform correctness (322 passed); retain measured recovery performance gap.
- [x] Implement private HTTP live-order exact lookup and bounded verified registration reuse; new regression tests submitted, final CI pending.
- [ ] Inspect pinned million-scale result; optimize block lookup and remaining recovery passes using measurements, then repeat scale gate.

- [x] First million-action single-source certification: all correctness gates pass, actual 71.276 MB cold /147.444 MB V9 /132.981 MB V10; gateway/recovery/lab peak miss targets.
- [x] Private order lookup and bounded registration cache cross-platform tests passed.
- [x] Implement direct single-run V9 construction, one-pass exact raw evidence comparison and fresh archive restore rollback-journal staging; tests/profiler submitted.
- [ ] Read 100k direct-build comparison, independently measure archive staging peak, then rerun million-scale against optimized code.
- [ ] Profile checkpoint reconstruction and hash/serialization hot paths on same source; optimize through measured native kernels or algorithms, retain semantic gates.

- [x] Direct V9 100k comparison Linux/Windows: ~79% less additional sampled build disk, exact state; final file ~6% larger.
- [x] Exact native per-entry journal hashing + fused reconstruction digest; default quality and long-cycle stress pass.
- [x] Direct V10 fingerprint locator construction with forced-collision tests; default quality passes.
- [x] Launch second pinned million-action certification with direct construction and updated digest; original gates retained; acceptance pending.
- [ ] Compare second million results, target remaining gateway bottlenecks and checkpoint prefix validation; continue backend async fills/experiment lifecycle and online sealing separately.

- [x] Add durable private HTTP fill feed with exact multi-fill pagination, passive execution visibility and restart-safe cursor; no storage duplication. Initial default quality passed at a529c6f; sparse-window regression a26888f pending final confirmation.
- [ ] Integrate private execution updates into versioned external decision windows, operator lifecycle/resume and formal comparison; server push remains optional and unimplemented.

- [x] Opt-in JSONL v2 timed information releases, independent quote midpoint effects, private execution updates and batch example; default regression tests passed.
- [x] Add verified catalog admission and primary-key historical range seek in read-only hybrid recovery; new tests submitted.
- [ ] Complete cross-platform V2 batch demo and seek benchmarks; audit information-delivery provenance and add realistic market policies, independent batch recovery and ranking.

- [x] Implement operator-owned batch catalog, per-trial atomic results, explicit terminal interruption and remaining-trial resume, derived journal reconstruction and read-only status CLI.
- [x] Implement per-case independent rankings only for complete cohorts, matched-seed descriptive comparisons with coverage and tie/direction validation.
- [x] Default quality 351 passed after lint/type fixes; prior v2 and indexed history advanced cross-platform CI passed.
- [ ] Confirm new full cross-platform CLI resume/demo, add real model/version provenance, mid-trial decision replay design and operator API/resource isolation.
- [ ] Read second million final report before claiming new performance gains; target durable throughput and online seal separately.

- [x] Previous batch operator resume/status/rank cross-platform integration passed (357 tests).
- [x] Fenced append removes redundant identity SELECT; paired cross-platform 20k tests (359 passed, +15.93%/+1.60% throughput).
- [x] Implement same-head offline V9/V10 incremental prefix extension with transactional exact evidence verification and rollback tests; 100k comparison started, final validation pending.
- [ ] Extend isolated candidate to accept new durable suffix, certify crash/rollback and unchanged original proof; no promotion until gate passes.

- [x] Second million exact state/evidence certification; material archive/checkpoint/V9 recovery improvements across runs, V10 catastrophic query-plan regression identified.
- [x] Fix bounded locator join order, 900k dual-OS plan and exact count regression measured (369 passed).
- [x] Implement committed V8 suffix sync to offline V9/V10 replica with exact metadata/history/rollback; default quality passed.
- [x] Launch third million gate (46703524748) and identical-copy per-block reclamation comparison (46703789613).
- [ ] Inspect third million full result and 100k reclaim comparison; pursue actual append authority, bounded incremental verification and workload-specific durable write/recovery profiling.

- [x] Third million gate completed, V10 end-to-end regression resolved; recovery 47.10s and build33.31s.
- [x] Per-block page reclamation 100k paired verification both platforms (378 passed), smaller retained file.
- [x] Experimental independent V9/V10 writer and source-free standalone hot seal with restart/rollback (375 default tests passed).
- [ ] Complete independent 3-cycle matched durability benchmark; verify hard process termination, stale lock recovery, online maintenance exclusion, bounded certification and actual throughput before production promotion.
- [ ] Integrate explicit operator lifecycle/API and richer world behavior; V8 remains default.

- [x] Independent V8/V9/V10 3-cycle append/seal/restart cross-platform comparison passed (382 tests, 16k actions, exact state).
- [x] Implement explicit bounded group commit, post-commit acknowledgement, failed-session invalidation and subprocess exit boundary regressions.
- [ ] Complete group-size throughput/p95 comparison; choose policy based on measured latency budget; automatic request coalescing requires explicit ordering/failure/ack protocol.
- [ ] Investigate adaptive compression block sizing and new native kernels only after matched workload evidence; independent writer million-scale and production lifecycle remain open.


- [x] Group commit measured cross-platform at unchanged FULL/DELETE; 389 tests each, including actual process exit boundary regression, 5.46x/9.67x local throughput at size 256. 
- [ ] Sustain larger independent-writer runs, compare adaptive group sizes under explicit acknowledgement budget, enforce operator lock/maintenance coordination and resource limits.


- [x] Implement first StorageLab import/read contract with optional SQLite/PostgreSQL/MySQL/DuckDB adapters; same-source S0/S1 matrix and native V10 comparison.
- [ ] Complete actual S0/S1 validation, repeated/rotated resource and durability tests; then embedded KV shortlist and end-to-end online writer comparison.
- [ ] Portable distribution gate: no required external database server, Docker, compiler or separately installed runtime; clean Windows offline launch/recovery test.


- [x] First 10k/100k normalized SQLite/PostgreSQL/MySQL/DuckDB screening passed; identify DuckDB ingestion inefficiency and unreliable MySQL size stats.
- [x] DuckDB multi-values import confirmed both scales; submit same-run paired column-vector screening.
- [x] LMDB vs SQLite KV real same-byte/group/index/head rollback screening on Linux, both scales exact; Windows portability fix and rerun pending.
- [ ] Repeat/rotate same workload, obtain actual MySQL directory/resource figures, compare embedded candidates including redb/RocksDB, concurrent runs and crash gates before architecture promotion.


- [x] Implement opt-in minimum-payload per-block codec selection without changing persisted format; add same-source block-size/codec policy benchmark and exact regressions.
- [ ] Complete cross-platform block policy comparison, then evaluate block byte-budget adaptation, dictionary compression and native column kernels; choose policy on size/recovery/random lookup tradeoffs.


- [x] Complete same-source 100k block policy cross-platform; keep default Zstd1024.
- [x] Bounded locality-ordered identity batch lookup with collision and corruption regressions; same-source dual-OS >3.7x paired query improvement.
- [x] Python fallback exact bit chunk kernel, all widths and padding tests; initial dual-OS microbenchmarks and width-adaptive dispatch.
- [x] Verify paired full 100k codec build/recovery across Linux/Windows; exact state and file length preserved, with no material end-to-end speed change.
- [x] Add independent peak traced Python allocation measurement for lazy integer-column selection; document the gap between microbenchmark and full V10 results.
- [x] Implement an isolated externally HMAC-anchored V9/V10/V11 candidate for V8 suffix sync and incremental seal, with complete audit fallback, corruption/token-loss/rollback regressions, and a 100k-action 16-round V9/V10 growth comparison. V11 runless-locator suffix/seal regression now passes locally; cross-platform and million-history growth certification remain pending.
- [ ] Add historical MMR inclusion proofs and explicit key/token persistence lifecycle; exercise hard process termination and larger history/round scales, then re-evaluate the candidate before any production change. V8 remains authoritative.

See [Storage Next locator range and historical authentication results](iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.

### Storage size target update (2026-12-03)
- [x] Certify a million-action offline V11 candidate at or below 20% of matched V8 bytes: 65,024,000 B / 331,878,400 B = 19.6%, with exact state and archive-table recovery.
- [x] Certify explicit Linux million-action V10-to-V11 migration at 63,373,312 B / 331,911,168 B = 19.09% remaining (80.91% reduction), exact independent recovery and unchanged V10 source.
- [ ] Repeat the explicit migration on Windows and compare 90% / 100% sealed prefixes with and without VACUUM on the same source.
- [x] Measure VACUUM peak disk in both contexts: an earlier multi-artifact direct-candidate sample reached 1,019,958,007 B; the fresh V10-to-V11 migration workflow with VACUUM peaked at 581,173,377 B. Keep the migration staged and account for its own source, temporary and output files.
- [x] Certify the verified-catalog duplicate-hash optimization at million scale: exact state/evidence passed and direct recovery improved 90.03s -> 79.24s (-12.0%) without weaker checks.
- [ ] Continue lowering direct recovery (still 2.0x V8 at 39.67s); keep V11 opt-in until million-action online append/sealing, crash/restart and production lifecycle gates pass.
- [x] Reuse the verified transaction-local append head in bounded groups; 10k-action FULL/DELETE comparison reduced fused head queries 98.8%, improved median write throughput 4.2%, and retained the final SQLite head/tail commit fence.
- [x] Stage ordered timeline evidence and batch group persistence (64-row timeline INSERT, 512-fill executemany); initial same-source 10k-action FULL/DELETE comparison improved median local GroupWriter throughput 11.0%, with exact independent recovery and 98.4% fewer unique timeline INSERT shapes.
- [x] Certify matched and mixed group bulk persistence plus 256-action acknowledgment latency on Windows/Linux CI; latest repeat showed +4.6%/+6.2% Linux and +16.9%/+18.4% Windows throughput with exact independent recovery.
- [ ] Stabilize platform-specific write results, extend heterogeneous identifiers and larger/fill-heavy workloads, and measure memory plus API/request P95/P99 before any production promotion.
- [x] Implement a canonical request-fingerprint fast path for exact submit/cancel payloads, with byte-identical fingerprints and exact independent recovery.
- [x] Repeat the 10k mixed FULL/DELETE request-fingerprint benchmark five times on Windows/Linux CI; median throughput gains were +1.8%/+3.7%, with equal retained bytes and exact independent recovery.
- [ ] Extend encoding comparisons to heterogeneous identifiers and larger/fill-heavy batches; measure memory and API-level latency before treating group-ack percentile changes as representative.
- [x] Evaluate one-byte uvarint direct return with the same 10k mixed FULL/DELETE workload on Windows/Linux; gains did not repeat (+1.6%/-1.0%), so remove the fast path and retain the original loop.
- [x] Replace per-action strftime formatting with equivalent compact UTC field formatting; fixed-date equivalence and local 10k mixed exact-recovery benchmark completed.
- [x] Certify timestamp formatting across Windows/Linux, five 10k mixed FULL/DELETE rounds each; median GroupWriter gains +3.8%/+5.7%, retained sizes equal and exact independent recovery.


### Isolated checkpoint compression and recovery (2026-12-04)

- [x] Implement bounded raw-content Zstandard dictionary checkpoint codec in the lab; bind sequence, base blob hash and canonical base-state hash, with frame and decompression budgets.
- [x] Measure one 100k resting long-ID Windows candidate against same-source V8/V14 references: 76.37% smaller than V8, exact independent business-state recovery, and about 26% lower peak recovery RSS than full-checkpoint V14.
- [x] Add abrupt post-commit process exit, corrupted-latest fallback and third-checkpoint base-pruning fallback regressions. Full timeline replay remains correct when the dictionary base has been pruned.
- [ ] The 80% file-family reduction gate remains unmet by about 2.62 MB. Profile and reduce the 11.98 MB sealed-block family and 4.48 MB checkpoint family under the same workload and durability.
- [ ] Define and fault-test base retention/rebasing for long-running dictionary checkpoints; repeat at least five alternating online/recovery rounds, compare Zstd 3/5/9/19, and account for complete lifecycle cost.
- [ ] Run the current-code 100k Linux candidate and, only after it passes, million-action Windows/Linux gates. Keep the candidate isolated until all gates pass.
- [ ] Continue the recovery path from measured hotspots: state replay and full-history verification dominate; assess authenticated checkpoint reuse only with compact journal semantics, periodic full audit, and independent restore intact.

See [`iteration-checkpoint-dictionary-lab-2026-12-04.md`](iteration-checkpoint-dictionary-lab-2026-12-04.md) and [`recovery-authenticated-checkpoint-research-2026-12-04.md`](recovery-authenticated-checkpoint-research-2026-12-04.md).
