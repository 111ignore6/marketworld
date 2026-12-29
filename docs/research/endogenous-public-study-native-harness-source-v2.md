# Native Windows public four-slot cohort harness (inert source)

This source contains no active workflow. It does not select any actual study
seeds or run any nominal worlds/exchanges/databases on import or in the pure
tests. Root must separately review the final composed host and external
verifier and publish the exact pre-seed design before seed derivation.
It deliberately does **not** release or run the simulator by default.

## Exact identities, without a commitment cycle

- Final composed host commit/tree are in the externally published design:
  use the corrected calendar-containing admission and exact actor/runner
  modules, not an earlier candidate. The harness is outside the host wheel.
- `driver_sha256`: SHA256 raw `native_driver.py`.
- `workflow_sha256`: SHA256 of canonical compact sorted JSON map (filename to
  raw SHA256) for exactly `native_stage_a.ps1`, `native_stage_b.ps1`,
  `native_stage_a_workflow_inert.yml.txt`, and
  `native_stage_b_workflow_inert.yml.txt`. This commits both bootstraps and
  templates before public seed derivation. The design binds raw inert
  templates, not future rendered activation workflows (avoid self-hash).
- `independent_verifier_sha256`: SHA256 canonical sorted filename→raw byte
  SHA256 map of `verify_endogenous_public_study_v2.py`,
  `endogenous_actor_replay_v1.py`,
  `verify_public_known_hold_pair_v1.py`.
  `metric_sha256`: raw `public_known_hold_pair_metrics_v1.py`.
  Owner approval must include exact hashes of all four; driver rejects extras.
- Independent final four-slot aggregate reducer raw
  `29ab418a30472400c14c47cc72656b08b8b3e1c6ceb4b66974a9d8884dd4c12d`,
  exact external commit `9e3d6750eed251af2153c79fc61c4aaaafbcb6d6`, tree
  `5a478a8052b63e0ef592467af8b2b847b6310637`, basename
  `aggregate_endogenous_public_study_v2.py`. This identity is hardcoded
  inside the driver and Stage A inert workflow, thus bound before seeds
  by the design's driver and workflow digest; separately listed in Stage A
  approval. Freeze bundle archives only source of the reducer, no execution
  or post-hoc selected assessment. Root uses it with all four safe slot
  receipts, including explicit technical failures and untouched slots.
- Prior proven native process lifecycle helper is copied from
  commit `6f9b9641207cb543e5f12ef4c88cec7a3af5e9da`, path
  `tools/public_known_hold_pair_native/native_driver.py`, renamed to
  `prior_native_driver.py`; raw SHA256
  `30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f`.
  Do not reimplement or modify the CreateSuspended/kill-on-close Job Object
  supervisor, per-tree samples or limits.
- Same exact prior retained runtime package (artifact 18076524963) and
  prior manifest/runtime lock SHA as qualified native diagnostic:
  CPython 3.12.10 Windows x64, isolated -I -B, pinned hash install from
  20-wheel runtime and pinned builder closure, fresh no-pip runtime, exact
  raw source archive/host wheel/source lock and installed-source readback.
  Prior artifact absence/expiry blocks preparation; do not silently rebuild
  the runtime closure or substitute a wheel.

All JSON owner envelopes are compact sorted-key canonical JSON UTF-8 bytes
(no newline) and committed separately. Python exact parsing rejects duplicate
keys, extra fields and hash/schema mismatch. Workflow placeholders must be
rendered once after review with actual commit/tree/path and exact byte hash.
Both templates use inert job conditions by default; no automatic dispatch.

## Stage A: actual nonexchange four-slot freeze

Root publishes exact external pre-seed design, then derives the four fresh
public slots using its fixed rule. No reroll. Root approves exact record
with keys:

```
version = endogenous-public-study-native-stage-a-approval-v2
scope = four-public-slots-nominal-fee-source-no-exchange
design_commit, design_sha256, source_commit, source_tree
prior_runtime_zip_sha256, prior_runtime_manifest_sha256, runtime_hash_lock_sha256
runner_files_sha256 = exact map of six files:
  native_driver.py, native_stage_a.ps1, native_stage_b.ps1,
  native_stage_a_workflow_inert.yml.txt, native_stage_b_workflow_inert.yml.txt,
  prior_native_driver.py
verifier_files_sha256 = exact map of four files described above
verifier_entrypoint = verify_endogenous_public_study_v2.py
metric_entrypoint = public_known_hold_pair_metrics_v1.py
approved_seed_slots = four ordered exact material records (slot,seed,nonce,counter)
aggregate_reducer_commit, aggregate_reducer_tree, aggregate_reducer_sha256
no_exchange_no_DB = true; stage_b_authorized = false; no_reroll = true
```

Only after all exact owner/code/source/wheel checks and actual isolated
verifier CLI help admission does driver derive and compare the four slots
against externally approved records. All four H0 nominal (true no shock)
and H nominal typed worlds are prepared with corrected zero-based formal
calendar, contrast and ledger SHA, common per-slot fee manifest and distinct
arm editions. Precommit contains arm commitments, all frozen input hashes,
and exact cohort identity, **not** execution authorization. Stage A cannot
call a market or initialize a DB. Never write raw nominal economic rows out
of memory. Frozen bundle contains only public engineering seed/stimulus
template/design/nominal aggregate commitments, exact fee genesis/edition
inputs (no participant bearer credentials), source/wheel closure and exact
external scripts. This public engineering cohort is not blind custody.
No raw future report frames, private ledger rows or actual trade/fee logs
are uploaded. Independent raw ZIP/manifest/precommit and safe summary need
readback verification before Stage B.

## Stage B: one exact precommitted cohort activation

Separate root approval only after verified actual Stage A outputs:

```
version = endogenous-public-study-native-stage-b-activation-v2
scope = four-fixed-public-pairs
external_precommit_sha256, freeze_bundle_sha256, freeze_bundle_manifest_sha256
design_sha256, cohort_sha256
slots = four exact ordered precommit slot arm-commitment rows
arm_order = ["H0","H"]
max_parallel_slots = 2
no_reroll=true, no_replacement=true, preserve_all_outcomes=true
no_HTTP=true, no_LLM=true, ranking_eligible=false, score_eligible=false
```

Windows driver validates frozen artifact, exact code/runtime, separate
activation and slot arm commitments before child host can create an exchange.
Each job runs its slot H0 then H exactly once. The proven separately hashed
native helper creates suspended process, binds kill-on-close job, strips
token-bearing environment and supervises the trusted host and independent
external verifier as separate subprocesses: 1 GiB sampled process tree,
pair/arm workspace, and DB bounds; 1800 seconds each child; 65-minute overall
job ceiling. These are sampled engineering observations, not hostile process
sandbox or hard OS allocation cap. Independent verifier receives a read-only
raw inventory hash and exact cohort/source and checks actual sealed tapes,
paid/carry and actor-intent replay; driver confirms raw evidence unchanged.
Host-only completion is not independent scientific evidence.

First wave fixed slots 1,2 (max2, fail-fast false). Second wave fixed slots
3,4 only after both first-wave jobs **technically** succeed. A scientifically
null, weak, opposite, non-binding, illiquid or unsupported outcome is not a
technical failure and does not prevent next wave; its exact safe result
retained. A technical red (including source/integrity or execution failure)
blocks later slots pending root classification. Never retry or replace an
attempted slot. If root determines later unattempted fixed slots remain
valid, an explicit separate continuation can complete their original seeds;
no automatic continuation. Wave-level safe status records gate. The matrix
does not provide a global malicious-operator-proof admission registry;
GitHub run-attempt 1, exact single activation, branch custody, and root
tracking of attempted/unattempted slots enforce the engineering rule.

Only six explicit safe per-slot filenames and safe wave status may upload;
no raw DB, paid/order/actor/fee trajectories, physical truth, private logs
or process output. Stage A source bundle upload is distinct from Stage B
safe aggregates. Host failure retains safe phase/completed/unattempted and
resource status; verifier failure retains safe independent-failure status,
not a fabricated scientific null. A child process can exit 0 yet have its
artifact/schema/inventory rejected. Explicit outer
`host-result-rejected-retained-no-retry` and
`verifier-result-rejected-retained-no-retry` retain the observed process
exit 0, rather than inventing a nonzero subprocess result. They are technical
RED, not verified outcomes. Independent output allowlist checks arm/actor/
market/physical/binding/liquidity schema; fixed proof constants, hashes and
numeric resource maps; bounded recursive maps and arrays, only exact
reducer descriptive literals, F01–F20/arm enums or hexadecimal digest strings.
No raw path, credential, order, account or participant rows. Jobs report
technical failure red while uploading only safe status. User-facing interpretation requires all four
precommitted outcomes and no formal ranking or real-hour claim.

## Verification limits

Pure source tests cover exact Stage A/B envelopes, scope and four slots,
canonical duplicate/overwrite guard, independent safe scientific-red vs
unsafe/raw/rank attempts, template inert matrix waves/technical gate
and safe allowlist, static guard-before-seed derivation and absence of actual
market call in Stage A. Python source compiles and help exposes commands.
Native PowerShell syntax/actual GitHub runner, retained prior artifact
availability, installed lock, external CLI execution, nominal commitments,
actual paid market/ledger replay and native resource measurements are
**not yet executed**. They remain separately approved Stage A/B gates.
