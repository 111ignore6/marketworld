# Source-only network primitive reconciliation

Exact source parents: PR31 `7499191d297dc031ef07d41f7595c9461d870083` and PR32 `601027658b1ef9b00341768a3e7069767816bec5`. Candidate based on PR31; no official trial/control API, scoring or economic_trial changes, no promotion or publication.

- Preserve PR31 fixed/stochastic V1/V2 generators and stochastic network header (schedule version and event SHA) and PR32 service-cost schedule and service ledger header. PR32 network_accounting.py and research_service_world.py are copied unchanged. Economic V1 generator, stochastic generator, research schedule commitment and network statements remain exact PR31.
- Reconcile network_world's internal generator to accept distinct schedule_version/service_schedule arguments. Service schedule is only allowed for canonical normal comparator. Any non-None service schedule (even empty) combined with stochastic schedule is rejected before generation; no implicit mixed world/scenario.
- Service world keeps its original ResearchServiceWorld wrapper and exact private research ledger header. Internal service projection is now private subtype of NetworkWorld; ordinary ledger writer/verifier rejects both wrapper and internal projection, without changing the service wrapper serialization. Ordinary fixed/stochastic NetworkWorld types keep exact existing header bytes.
- Independent ordinary verifier reconstructs full world (including private truth and event schedule, not just public projection/summary) and exact ledger bytes; tampered retained ledger/trailing evidence still rejected. Service verifier uses trusted config+severity for exact reconstruction unchanged.

## Differential isolated-source proof
Executed three independent source-path Python processes (not importing both versions into one process), each original exact checkout and combined candidate. Three seeds including 42, 43, high-entropy deterministic fixture; standard 20 firms/100 backgrounds. All five fixed and stochastic V1/V2 profiles; elevated/severe service on normal comparator; 24-window and 60-day cadence spots. Comparing SHA-256 over all private truth, public history/formal projections, firm specs, initial accounts/funding, summaries, original independent schedule commitments and eligibility diagnostics, exact ledger header+full ledger digests:
- PR31: 64 cases, zero differences.
- PR32: 40 cases, zero differences.
- Candidate union: 72 distinct outputs (32 shared canonical cases), zero differences.
- Every principal network/service cell independently re-wrote and reconstructed retained ledger, digest equality; cadence network spots compare generated digest (service cadence also writes/re-verifies).
- 16 selected exact isolated-source golden fixtures retained in tests (2 seeds, fixed/stochastic normal/noise/supply and service elevated/severe).
- No operator or participant actual trading; these are generator and ledger primitive checks only. Broader combined market path, research manifest and edition contracts must be separately composed and qualified. V2's existing horizon-dependent reserve genesis is not changed. No scientifically qualified mixed scenario schedule or official competitive scoring implied.

The differential harness and raw JSON hash manifests are in isolated source evidence, not official leaderboard artifacts.

## Exact completed checks and archive

Post-format differential rerun exact equality with preformat outputs and both isolated source checkouts, zero mismatches in all 72 distinct cases. Native Windows was not run for this source-only reconciliation; generator and independent ledger checks executed on Linux. Candidate primitive patch SHA-256 aa84f4a9fc449e09eb9a8e2bfd7d3f5845dc0c8bab12771bb8119a4c6e4f115c, staged candidate Git tree 36f66cd2e899cfd2def2ca05183a3697fbd95c74, base exact PR31 7499191d297dc031ef07d41f7595c9461d870083. Strict mypy three source files passed and Ruff clean. 47 focused tests passed, one deselected intentionally (PR32 official admission test outside this primitive-only scope; integration owner must wire/check it separately). Includes 16 frozen isolated-source ledger/header/truth/history/trading/summary fixtures.

Corrected PR32 119540bf33ecb3981f93c7c3851066298eb6e583 changed only workflow/tools; remote per-file blob identity confirmed for network_accounting, research_service_world, network_world, economic_world and network_statements against 601027658b1ef9b00341768a3e7069767816bec5. Thus the exact primitive output proof applies to both PR32 revisions.

Evidence digests:
- pr31.json: a7ce9f200d92fe6eba043fd14891d7d21d46640c9c047c835a138e8a8274a57a
- pr32.json: 66ac4fac06b2bf989f943b269c2f550907ff43645e8288edef5be0046359d63a
- candidate-formatted.json: 8e89629b928d1974b5e6bb164f9bd55738cb9e3a8bb88a9ea97b2229de4f2c76
- regression-formatted.log: 484e8c015a0a817836f005716c09c6d4241907c568c8bd0d50c2ab77774538cb
- compare_generators.py.txt: 42df9e2e5c47f7b7baa554f2b8b25569a3dc5633f8da3b4719b8b1118e755aed

The branch carrying this directory is docs-only source proof; it must not be treated as an executable integration branch or formal product claim. The stored patch is meant for reviewed integration in a separate branch with explicit edition contract, combined actual market trial and independent qualification. No hidden holdout seeds, no raw private accounting rows or scores in hash-manifests.
