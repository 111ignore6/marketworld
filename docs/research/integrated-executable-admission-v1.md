# One executable integration admission contract — design, not an admitted profile

Exact target repaired PR63 c7f3d39bb7e50338bf1788b8ac89c35eaf940196, repaired reference client evidence d5d47ab77c88c80a8e0074c22cbbd724e2b03e1c. Reviewed actor source eb26b7e5b58f4776ff70551c56f0593e177197b3; bound fee genesis 9d8dfe8b59aada3531999f6f1b80e66eb8bfaf11, manifest 5154d02281f7d6866aca54e9c0ab025dcf26dc96, actual opening proof 8f2137a9f04f361b2b7f8431455218e31ff3f4cd, transition plan 58c05bda3e54439f0b10640a29ef32c64be96db0; nominal-physical source 4b7cfa4e5b30ef26d65a2808f6512b378a2f6270; independent risk observation d7d608e7012a2d0bf663187324734430e659823a. Read-only source design. No live runs/default/source merge. Prior [PR63 compatibility audit](https://github.com/111ignore6/marketworld/blob/evidence/pr63-coherent-integration-audit-v1/docs/research/pr63-coherent-integration-audit-v1.md) remains relevant.

## 1. One explicit target registry row

New entrypoint/profile only. No combinatorial public switches. All components below REQUIRED for this target, not already qualified. Return concrete trusted adapters only when real implementations exist and exact source lock matches; no stubs, no unimplemented capability declarations. No product/competitive admission until exact composed sealed evidence and qualification grant. Known-engineering-scripted, unranked.

| Component | Frozen target |
|---|---|
| Profile | marketworld-integrated-admission-v1 / nominal-physical-actor-carry-quote-risk-research-v1 |
| Clock | 20/100, 120 actual one-session/day historical, 30 days ×24=720 formal market, stride4=180 decisions, accelerated 2s decision budget; real-hour and six-grid distinct |
| Economy | economic-network-accounting-v2-nominal-physical-v1-research; required competitive goods asks + nominal final demand from formal D0, fixed normal schedule, exact authorized PhysicalShock, no extra service/stochastic combinations |
| Historical actors | fixed-lots/genesis-open direction, inventory-v1 single-level maker, reference-on-untraded-v1, seeded-stratified roster, bounded-willingness and notional liquidity, seeded-phase-permutation-v1 from tick1, group16, carry-aware reserve cap for every buy |
| Formal actors | same refresh/maker/roster/willingness; role-notional-sizing-v1 and prior-traded-close-v1 from tick121, actual completed prior close captured before each new day; carry-aware exact risk budget. No ladder |
| Fee/genesis | account-carry-fee-v1 at 5bps, lot1, FeePolicyInitManifestV2/FeeExecutionEditionV2/FeeBoundExperimentConfig from genesis, V14Lab. Carry covers all actual sides/instruments in durable sequence/trade-index order, unit-share-ceil-v1 reserve. No legacy/unbound init |
| Transport | distinct bound carry-v2 contract, explicit aggregate depth, same-window complete private fill pages + scoped paid fee/remainder, terminal receipt v2 + terminal-failure-private-v1, same decision schema/cursor/timing/visibility. Missing ACK retains private failure only |
| Evidence/risk | independent paid settlement/remainders and terminal executable v2; required new independent-quote-risk-account-carry-v2-research using full-resolution third-party quote support, x2 mids, local prospective carry per cut. Explicit precommitted engineering diagnostic depth500bps held qty, age4 ticks, tiny print100bps (not calibrated). Unsupported quote risk = null, no invented score/rank. Legacy risk prototype incompatible; deny admission until real adapter exists |

Do not silently admit old Plan ID, legacy per-fill scorer, old copied formal module without scheduler, canonical physical branch, partially read fill pages or arbitrary simulator operator events in this row.

## 2. Acyclic identity

Canonical strict JSON, exact bytes (reject unknown/duplicate fields, NaN, bool-as-int), explicit version/domain. External source lock manifest independently freezes actual installed relative-path file digests, source commit/tree/artifact and dependency/runtime versions. Verify bytes before market I/O. Include actual economy, actor stage modules, ledger/checkpoint/fee trace, host/transport completion and retention, risk/replay workers. Old source_attestation covers only selected host modules; not enough. No self-reference: don't embed run-specific expected hash into source whose own bytes determine that hash. External precommit supplies expected identity.

1. **PolicyPlanCore** immutable bytes: new version/profile, world config and private source-plan/seed/stimulus commitments, economic/actor-stage/fee/cadence/risk/transport vector above, permitted visibility and actual-source-lock SHA. New core SHA distinct from old script/Plan. Private raw seed/command/nonce protected; public gets allowed commitment/capability projection. Known demo not blind.
2. Regenerate exact world baseline+roster from admitted private core, derive original nested InitManifest (20/100, history120+720+1=841, events=[] for continuous history, cash-only entrant, explicit 5bps/unit lot). Wrap actual FeePolicyInitManifestV2; compare exact externally frozen manifest bytes.
3. Existing build_fee_execution_edition(manifest, economic_plan_sha256=NEW core SHA, actual_source_sha256=verified source lock SHA). Check external edition bytes. PreparedFeeExecution builds bound FeeBoundExperimentConfig with manifest+edition hashes and bound config fingerprint. Do NOT feed admission hash into fee edition; cyclic.
4. Derive **public contract core** canonical bytes from admitted policy and allowed public stimulus metadata. Exclude own hash/admission hash. Bind depth/pages/receipt visibility, timing, fee/carry rule, request/receipt schema and scopes. No hidden truth/seed.
5. **AdmissionEnvelope** canonical {version, core_sha, source_lock_sha, manifest_sha, fee_edition_sha, bound_config_fingerprint, public_contract_core_sha, risk_policy_sha}. External expected digest freezes entire profile. Served wrapper includes admission_sha/contract_core_sha; readiness echoes both + fee/paging/receipt version. Every window/terminal/evidence binds admission_sha and exact origin revision/cursor. Persisted run-created fee binding references edition referring to core. Independent verifier reconstructs entire envelope from external frozen bytes and actual stored config. Individual solver invocation/source commitment separate per entrant, not shared market identity.

## 3. Typed execution contract and real source seams

The following is an interface target, not a placeholder implementation. No callable names accepted from untrusted input; one closed registry row, concrete trusted adapters only. Missing adapter = fail closed before qualification or source admission.

```python
@dataclass(frozen=True, slots=True)
class PreparedAdmissionV1:
    core_bytes: bytes
    source_lock_bytes: bytes
    admission_bytes: bytes
    expected_admission_sha256: str
    fee: PreparedFeeExecution
    risk_policy_bytes: bytes
    public_contract_core_bytes: bytes
    economy: NominalPhysicalAdapterV1
    actors: CarryActorStageAdapterV1
    transport: CarryPacedTransportV2
    evidence: BoundPaidQuoteRiskVerifierV2

def prepare_qualification(core_bytes, source_lock_bytes, manifest_bytes,
                          edition_bytes, admission_bytes, expected_sha,
                          package_root: Path) -> PreparedAdmissionV1:
    # Validate actual source, exact registry row and regenerate genesis.
    # Construct real fee binding, exact admission and all concrete adapters.
    # One externally authorized unranked qualification only.

def execute_qualification(output: Path, prepared: PreparedAdmissionV1):
    # Same prepared object for all phases, no detached legacy manifest.

def verify_completed_evidence(database: Path, prepared: PreparedAdmissionV1,
                              artifacts: VerifiedArtifactReferences):
    # Independently verify actual sealed state, tape, settlement, risk, transport.

def admit_product(prepared: PreparedAdmissionV1, qualification_grant):
    # Require independently verified sealed evidence of exact source/profile,
    # supported platform/protocol; no automatic promotion from tests.
```

Concrete implementation:

* **Fee:** fee_policy_manifest.py:75–103 exact v2 wrapper,192–242 build/verify external edition; fee_execution_init.py:36–79 actual bound config/initializer; :205–217 externally bound recovered config verification. Forthcoming PreparedFeeExecution and bound history/tape replay wrappers from fee agent own immutable bytes/config; use those same wrappers throughout, no naked manifest config reconstruction or generic override. Actual all-account FeeSettlementTraceV2 pending; single implementation derives ordered paid cash/positions/fees/remainder independently and verifies journal/SYSTEM:FEES/actual state. Own paid fill projection derives from same trace and locked observation/cursor, not page-local reset. Share this trace with risk replay. Carry-cap formulas in historical and formal maker/taker/value/noise/role budget must use q*(p+ceil(p*f/10000)) and actual available cash; old aggregate floor under-reserves at low prices.
* **Nominal physical:** actual network_world.py:658–689 generate_nominal_physical_world(config, physical_shock=None|typed), write_nominal_physical_ledger, verify_nominal_physical_ledger(expected_shock=...). New adapter owns baseline+branch, not old canonical Plan.world/branch_physical_world/ledger writers. At accepted end D5 actual logical264/w144/36 decisions, record head/revision/state, regenerate branch under SAME nominal policy and exact command. Compare all120 historical public views, truth through accepted D5 inclusive (126 rows), consumed formal144 windows before acceptance; keep domain-tagged truth/public prefix proof. Verify branch ledger with exact expected shock independently, exchange state unchanged by branch. **Separate time boundaries:** authorized own-recipient fact D6 origin265, effective physical change D8 (first market w193/logical313, daily truth governed by generator), public announcement D10 origin361/w241. At each market tick use exact as-of PublicWindow + due scripted news only, own fact only recipient/time. Daily truth may change before public announcement; normal lagged disclosures may reflect actual effects. Do not demand identical price/tape/public projections after effective shock, nor reveal future truth. Nominal physical fixture tested five-firm/six-grid/same-day effect/public release, not actual delayed PR63 24-grid trading; new branch adapter required.
* **Actors:** new carry-aware composed module from eb26... actor algorithm, same history refresh from tick1 and formal role/anchor activation121; use actual previous completed trade close before next advance, durable anchor reconstruction. New order subsequence evidence verifies actual emitted chronology at all840 ticks, not every omitted/no-intent choice. Do not mutate old frozen momentum/role/actor modules; new source lock. Group16 matches existing atomic settlement; actual carry+refresh combination not yet executed.
* **Transport:** new runtime from repaired PR63, reuse verified auth/admission/decision/receipt and finish_with_retention/retain_terminal_failure (c7f3...:80–104,774–777,875–876) not old run_session with changed constants. Lock depth/pages/terminal/failure-retention capability at entry. Missing ACK retains private evidence only, no public completion. New bound own fee projection and complete final unseen fill pages same revision and verified cursor, own carry and exact paid/remainder before/after, public contract no other-account secrets. New protocol, old clients must not silently attach. Repaired client reference source is per-entrant, not common solver requirement.
* **Risk:** d7d... risk source 25–63 explicitly legacy fee,245–275 naked manifest/config,342 actual per-fill rounding,178 hypothetical per-fill rounding. New BoundPaidQuoteRiskVerifierV2 must use bound replay context and shared paid trace, exact actual carry at every cut. Own-orders excluded, two fresh third-party top levels, exact x2 midpoint, full 721-grid supported or risk metric null (never hide gaps via decision grid). Clone actual carry independently per cut, update across prospective sales/instruments, no mutation and no carry shared between hypothetical times. Partial liquidation/residual not bound. Legacy risk missing/carry incompatible; reject this profile until concrete adapter. These parameters engineering diagnostic not calibration; no formal rank.

## 4. Safe staged merge on ONE integration branch

1. Start from repaired PR63 c7f3..., preserve source/client retention and top_price_depth accessor. Three-way merge fee engine/genesis and fee agent's bound wrappers/trace/projection (PR56 copy of runs/experiment.py would remove PR63 depth method). Add exact nominal source and new adapter; no legacy guard deletion. Preserve actual old artifacts.
2. Add new carry-aware actor/history/formal modules, not edit frozen prior role/anchor/actor modules. Previous actor Plan attests original legacy accounting, experiment, checkpoints, service etc; combined carry package MUST reject old actor profile rather than weaken source hashes. Old IDs and original qualified source/artifacts remain together.
3. Complete actual carry paid interface and carry quote-risk adapter, connect new private Plan/typed registry to new operator runtime and bound replay. Freeze external actual source and one admission identity; check exact constructors, old artifacts and unsupported combos, no available callback or score if missing concrete implementation. No qualification until code works. No additional isolated market samples for these adapters if not proving distinct defects.
4. Root-approved one targeted coherent actual public HTTP/V14 group16 qualification of combined source: actual history->formal state/fee continuity, positive fee carry on actual fills including passive if present, own paging/cancel/reject/retry, actor ordered schedule, as-of physical accept/effect/release, actual terminal receipt and independent risk/settlement reconstruction. If short prefix needed, don't fake complete product; no reroll/tune. Native Windows target and full720 logical separate from actual real hour. Seal/verify exact combined source and evidence, then issue narrow product grant for qualified platform/protocol. Official rank remains disabled until separately blinded, precommitted comparable full cohort, timing/auth/security/holdout and risk calibration gates. Board keys require complete identical profile/transport/fee/risk/scoring and seed-set identities, never average prior mixed profiles.
5. Simulator remains legitimate distinct unranked setting with user-approved arbitrary events, optional models/cadence only if supported; fee immutable for run. Never route mutable simulator overrides into competitive admission. PR64 blind separate; known engineering seed not blind.

Current target row is **not yet runnable**; individual actor, fee genesis, nominal generator and legacy risk proofs are not combined production qualification. The code path above must exist before qualification; no schema stub or default promotion.
