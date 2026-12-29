# Endogenous trusted-local participant v1 — source-only seam

**Scope:** additive branch based on exact dccb8dfc17b860cadd3e2b92392ca4e15ce67e3e.
Supersedes source-only cb5591e2 after independent audit; do not activate that older candidate.
No seed, nominal world, market, DB, native workflow, participant competition,
or user computer has been started by this source change. No new portable
package has been built or delivered. The earlier Windows portable preview,
old B0 qualification, fixed four-pair hold experiment, free simulator, and
old SDK bytes remain independent. Do not imply formal rankings, hidden seed
custody, hostile-process sandbox, live LLM reasoning, or real-hour timing.

## Narrow actual backend entry point

The existing `run_bound_operator(output, inputs, *, trusted_announce)`
signature/qualification-only path remains; its positive-paid-fee gate and
prior receipt retention are unchanged. The new explicit function is

```python
from marketworld.scenarios.bound_operator_runtime import run_endogenous_local_participant
from marketworld.scenarios.endogenous_local_participant import FrozenEndogenousLocalAdmission

# `inputs` is externally frozen FrozenOperatorInputs for installed source,
# the opt-in endogenous-public-value-v1 physical core, fee manifest/edition,
# base transport, base contract, base admission and risk execution identities.
# These local raw bytes/digests were independently frozen before market.
local_inputs = FrozenEndogenousLocalAdmission(
    local_contract_bytes, expected_local_contract_sha256,
    local_admission_bytes, expected_local_admission_sha256,
)
run_endogenous_local_participant(
    new_owner_protected_output, inputs, local_inputs=local_inputs,
    trusted_announce=write_protected_session_without_printing_bearer,
)
```

Trusted preparation can reuse existing `prepare_policy_genesis` and
`prepare_bound_admission`, then derive the exact local records with
`endogenous_local_participant.derive_endogenous_local_records` using the
actual base contract/admission/transport bytes and their external commitments.
This deterministic derivation gives no launch permission. The runtime first
reconstructs the exact actual installed source and base admission, then
reconstructs/compares the independently frozen local bytes, before creating an
output directory, exchange DB, or bearer. Actual `EndogenousPolicy` is the
same bounded opt-in profile in history and formal windows, not a second
exchange or altered free mode. Base H-only typed physical stimulus remains
required, not a fake H0 physical control.

Each session uses the existing 120 history sessions, 720 formal windows,
180 typed decisions, 2s actual decision budget, 181 independently replayed
own paid cuts, terminal tick841 and actual ACK budget5s. API routes and
fee/decision transport schema are unchanged: `GET /contract`, `/history`,
`POST /ready`, `GET /window`, `/private-fills`, `/status`, public
`/market-feed` and `/market-depth`, typed `POST /decision`,
`GET /terminal` and `POST /terminal-ack`. `/decision` still returns 202
**admission only**, not an actual matching receipt. The five scoped readiness
heads retain their exact existing names; use the local admission/core values.

New contract core version
`marketworld-endogenous-local-participant-public-contract-core-v1`, envelope
`marketworld-endogenous-local-participant-admission-envelope-v1`, both
`participant_profile=endogenous-local-participant-v1`, `trusted_owner_local=true`,
`qualification_only=false`, `ranking_eligible=false`, `score_eligible=false`.
They bind exact endogenous actor-policy SHA256 and the same private economic
core, fee execution, source-lock, transport, risk policy and risk execution.
The local core additionally commits the internal base core/admission hashes and
the exact terminal completion policy and `terminal_record_binding=canonical-account-orders-fee-cut-v1`;
local envelope commits the same record binding, policy digest
and local core digest. The outer payload hash/ready/terminal/ACK use **new
local** digests; old identifiers are not accepted. The top-level fee wire
version and mode remain original bound-carry accelerated transport; callers
must inspect and authenticate the distinct nested core/envelope.

The callback receives actual URL, entrant bearer, plan commitment, transport,
local admission/core digests, local participant profile and nonranking flag.
It is the trusted launcher's obligation to create and verify owner/SYSTEM
protected DACL, share the exact session only with its trusted participant,
and clean token afterward. This module does not create or validate OS ACLs;
same-owner/admin code is **not** isolated. Listener is existing 127.0.0.1;
not a LAN or external cross-machine authentication claim.

## Legitimate independent completion, no fabricated activity

The unchanged prior completion helper from 249f684... is reused as an actual
receipt cross-check AFTER complete independently recovered engine, projection,
risk and paid settlement. Its own fill rows are exactly the emitted rows
compared against independent durable replay, not fetched from participant
input. All 181 actual own cuts are required. No fills with actual unchanged
cash/inventory, no-fee fills with real fee carry, and positive-paid fills are
valid and distinct. A valid outstanding reserved order or residual position
does not force settlement; terminal actual cash-only return remains null
unless both holdings and orders are actually flat. No forced fill, liquidation,
cash mutation or performance success.

Terminal status `bound-local-preview-independently-replayed` includes
`participant_profile=endogenous-local-participant-v1`,
`terminal_completion_profile=trusted-owner-bound-preview-completion-v1`,
and `execution_outcome` exact receipt-backed category/aggregate. The server
verifies the actual wrapped terminal against the actual account/order/carry
state and receipt-derived outcome before opening terminal readiness. A new
`execution_outcome.actual_terminal_records_sha256` binds the canonical exact
recovered account, scoped own order list and terminal fee state, with domain
`{version:"canonical-account-orders-fee-cut-v1",account,own_orders,terminal_fee_state}`.
The actual recovered AccountObservation DTO's tuple positions and order-side
enum are detached through the SAME canonical JSON wire transformation as the
HTTP bridge, before strict field validation. The served terminal recomputes
its binding, exact remaining order reserve, per-symbol reserved shares,
position available quantity, cash and fee remainder. The independent verifier
must derive this binding from actual recovered records, not accept a host summary.
Only
successful authenticated final HTTP ACK of that exact terminal digest can
complete the new profile. No ACK, wrong digest, incomplete replay, fraudulent
zero fills, or bad source fails before public completion. Safe public-result
status is `completed-endogenous-local-participant-unranked` and contains
category/coverage/receipt identities without exposing individual own positions.
Actual verification details remain in protected private local files.

Existing base artifacts are retained under their original filenames; wire
local records are additionally retained as
`private-endogenous-local-contract-core.json` and
`private-endogenous-local-admission-envelope.json`. New completion evidence
`private-full-local-participant-evidence.json` is not labelled qualification.
Current operator still reports independent actor intention replay false;
a separate actual participant-aware external verifier must reconcile all-party
paid/actor tape before broader scientific acceptance.

For that verifier, the NEW local profile alone retains protected raw files:
- `private-local-background-windows.jsonl`: 720 canonical+LF records in actual
  order, each {market_window,logical_tick,actual_background} with exact decoded
  frame.background_bytes (canonical roundtrip proven), flushed and fsynced.
- `private-local-role-sizing-audit.json`: exact final.role_sizing_audit_bytes,
  **no trailing LF**, fsynced. Existing `private-endogenous-actor-audit.json`
  retains the full actual policy audit canonical+LF; all three raw hashes and
  sizes are checked and recorded in the safe evidence.
- After actual ACK, `private-local-protected-inventory.json` lists hashes/sizes
  of fixed required raw replay inputs including sealed DB, source/fee/admission,
  history, actual frames/decisions/own pages, role/actor audit, terminal/ACK and
  full local evidence. It is canonical+LF, fsynced; safe public-result carries
  inventory digest, size/count and the three actor-file digests. It excludes the
  inventory itself and later public result; a separate native supervisor
  independently verifies additional process outputs. No recursive private scan
  or raw public upload. Owner-controlled local retention is not a hosted archive;
  replay before hosted runner cleanup and publish only scoped safe evidence.
  No automatic expiry duration or durable raw hosted retention is claimed.

## Trusted external SDK (stdlib)

The exact earlier approved SDK bytes are copied unchanged to
`tools/endogenous_local_participant/base_bound_admission_sdk.py.txt`,
SHA256 58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5.
The versioned `endogenous_local_participant_sdk_v1.py` adapter verifies those
bytes before loading them. Old SDK rejects the new profile; the adapter rejects
old contract and independently validates exact new local and internal base
identities. It inherits existing page/deadline/decision/terminal hash and ACK
logic and reconciles the actual complete own receipt category before ACK,
including exact served account/order/fee-cut binding and reserve arithmetic.
At EVERY current cut before strategy receives it, independently accumulated own
receipts must equal current account cash and nonzero holdings, and exact active
orders, available/reserved quantities, cash and fee carry must reconcile.
Contradictory rehashed records fail closed before policy or ACK.
Receipt list SHA is streamed; full receipt rows are not retained in memory.

```python
from pathlib import Path
from endogenous_local_participant_sdk_v1 import load_sdk

SDK = load_sdk(Path("base_bound_admission_sdk.py.txt"))
# The trusted launcher supplies the same five MW_PRODUCT_* environment entries
# as prior preview; expected admission/core are the independently frozen LOCAL values.
with SDK.from_env() as sdk:
    opening = sdk.open()
    for _ in range(180):
        current = sdk.next_window()
        # Explicit hold is legal: use [] or own bounded typed trading strategy.
        sdk.submit(choose_actions(current["window"]), "own-policy")
    result = sdk.finish()
```

Do not print bearer or infer credentials/expected commitments from public
contract. The existing 2s budget is for bounded deterministic clients, not
long external LLM inference. No frontend, forecast/board, new launcher / CMD,
wheel, source lock, or native qualification provided here.

## Verification at this source step

Thirteen pure/synthetic tests pass on Linux Python 3.12.16, imported against the
coordinated endogenous source, with actual ASGI route assembly/TestClient but
no listener or market. Base preparation authority is explicitly stubbed in
the ASGI fixture. The real old bridge wire and new local route identities were
compared (same transport/schema), local not-ready/wrong base digest/wrong
bearer rejected, new ready accepted, old exact SDK rejects the new core, new
SDK accepts it. Receipt counterexamples verify no-fill hold and no-fill
reserve/nonflat, actual fee carry, positive buy/sell, false cash, bad available
quantity, incomplete 181 cuts, wrong ACK, fabricated category, and streaming
whole receipt digest from more than one committed cut. Entrypoint probes show
old signature selects local=None and bad external local commitment fails before
output/bearer, and fixed local protected inventory rejects missing or mismatched
actor audit entries. Independent RED replay on the older exact cb5591e2 candidate:
1) false server acceptance of 2-share remaining buy with only 1001 (one-share)
   reserved cash even when outer terminal digest recomputed;
2) false SDK acceptance of the same contradictory terminal;
3) false SDK acceptance of contradictory current reserve/cash/positions before
   strategy receives the cut; and
4) false rejection of a real AccountObservation tuple even for legitimate hold.
The four targeted new tests RED on that exact earlier source (three failures and
one genuine error), corrected tests GREEN. These are not actual market or
native/source-attestation proofs.

Next only after separately reviewed exact composed source and fresh external
source lock: Windows trusted local participant rehearsal with distinct frozen
independent entrants and hold/random controls, actual HTTP cuts, actual paid
settlement, terminal ACK, independent entrant-aware actor+all-account replay
and actual UX evidence; retain all outcomes, no forced trading or reroll.
Keep forecast and board work separate until this actual participant path works.
