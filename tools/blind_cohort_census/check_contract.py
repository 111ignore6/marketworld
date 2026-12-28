"""Pure contract diagnostics only: fixed synthetic hashes, no seed draw/market.

No real private plan, DB, registry/census filesystem or independent verifier
is created. Internal threshold-state fixture below is arithmetic only, never
a verified result. Public verified-event replay must fail on absent verifier.
"""
from marketworld.scenarios.bound_policy_core import canonical, digest
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1
from marketworld.scenarios.blind_control_plan import (
    BlindStudyCommonV1, ARMS, build_common_bytes, private_seed_commitment, seed_reuse_commitment,
)
from marketworld.scenarios.blind_client_binding import (
    policy_rng_commitment, validate_role_invocation_descriptor, _BASE_ENV_KEYS,
    R_POLICY_SEED_ENV, R_POLICY_COMMITMENT_ENV,
)
from marketworld.scenarios.blind_cohort_census import (
    BlindCohortRosterV1, PriorBurnRegistryV1, VerifierIdentityV1, ZERO_HEAD,
    _Census, _event, _roster_record, _seal_record, build_burn_registry_bytes, replay_census,
)


def h(value):
    return digest(value.encode())


def refuses(fn, label):
    try:
        fn()
    except (ValueError, RuntimeError):
        return label
    raise AssertionError("unexpected accepted " + label)


artifacts = ExpectedRuntimeArtifactsV1("1"*40, "2"*40, "3"*64, "4"*64, "5"*64)
source = h("fixture-source")
metric = h("fixture-metric")
salted = tuple(h(f"fixture-salted-{i}") for i in range(8))
reuse = tuple(h(f"fixture-stable-{i}") for i in range(8))
raw = build_common_bytes(source_lock_sha256=source, artifacts=artifacts,
                         ordered_seed_commitments=salted, ordered_seed_reuse_commitments=reuse,
                         metric_protocol_sha256=metric)
common = BlindStudyCommonV1(raw, digest(raw), source, artifacts, metric)
priorraw = build_burn_registry_bytes(())
prior = PriorBurnRegistryV1(priorraw, digest(priorraw))
verifier = VerifierIdentityV1(h("fixture-verifier"), h("fixture-verifier-invocation"), h("fixture-verifier-runtime"))
rows = []
for slot in range(8):
    for kind in ARMS:
        aid = f"seed-{slot+1:02d}:{kind}"
        role = "hold" if kind in ("H", "H0") else kind
        rows.append({
            "arm_id": aid, "arm_kind": kind, "seed_slot": slot,
            "seed_commitment": salted[slot], "pair_commitment": h(f"fixture-pair-{slot}"),
            "source_lock_sha256": source, "manifest_sha256": h(f"fixture-manifest-{slot}"),
            "execution_sha256": h(aid+"execution"), "fee_edition_sha256": h(aid+"edition"),
            "bound_config_fingerprint": h(aid+"config"), "client_binding_sha256": h(aid+"client"),
            "sdk_artifact_sha256": h(role+"sdk"), "participant_artifact_sha256": h(role+"participant"),
            "invocation_sha256": h(role+"invocation"),
            "private_policy_rng_commitment": h(f"fixture-policy-rng-{slot}") if kind == "R" else None,
            "transport_commitment": h(aid+"transport"),
            "public_contract_core_sha256": h(aid+"contract"), "admission_commitment": h(aid+"admission"),
            "risk_execution_sha256": h(aid+"risk"),
        })
roster_raw = canonical(_roster_record(common, prior, verifier, rows))
roster = BlindCohortRosterV1(roster_raw, digest(roster_raw), common, prior, verifier)
assert "private_ordered_seed_reuse_commitments" not in roster.public_commitment()
# Fixed arithmetic seed material, explicitly fixture constant, no CSPRNG draw.
fixture_seed = 2**255+123
assert private_seed_commitment(fixture_seed, "1"*64) != private_seed_commitment(fixture_seed, "2"*64)
assert seed_reuse_commitment(fixture_seed) == seed_reuse_commitment(fixture_seed)
burnedraw = build_burn_registry_bytes((reuse[0],))
burned = PriorBurnRegistryV1(burnedraw, digest(burnedraw))
denied = [refuses(lambda: _roster_record(common, burned, verifier, rows), "burned_stable_seed_rejected")]
changed_raw = build_common_bytes(source_lock_sha256=source, artifacts=artifacts,
                                ordered_seed_commitments=tuple(h(f"new-salt-{i}") for i in range(8)),
                                ordered_seed_reuse_commitments=reuse, metric_protocol_sha256=metric)
changed = BlindStudyCommonV1(changed_raw, digest(changed_raw), source, artifacts, metric)
changed_rows = [{**r, "seed_commitment": changed.record()["ordered_seed_commitments"][r["seed_slot"]]} for r in rows]
denied.append(refuses(lambda: _roster_record(changed,burned,verifier,changed_rows),"new_nonce_cannot_reuse_stable_burn"))
denied.append(refuses(lambda: _roster_record(common,prior,verifier,rows[:-1]),"incomplete_39_arm_roster"))
unstable = [dict(r) for r in rows]
unstable[9]["invocation_sha256"] = h("different-hold")
denied.append(refuses(lambda: _roster_record(common,prior,verifier,unstable),"different_H_H0_client_rejected"))
reused_r = [dict(r) for r in rows]
reused_r[7]["private_policy_rng_commitment"] = reused_r[2]["private_policy_rng_commitment"]
denied.append(refuses(lambda: _roster_record(common,prior,verifier,reused_r),"duplicate_R_policy_seed"))
rb = build_burn_registry_bytes((rows[2]["private_policy_rng_commitment"],))
denied.append(refuses(lambda: _roster_record(common,PriorBurnRegistryV1(rb,digest(rb)),verifier,rows),"previously_burned_R_policy_seed"))
non_r = [dict(r) for r in rows]
non_r[0]["private_policy_rng_commitment"] = h("invalid-non-R")
denied.append(refuses(lambda: _roster_record(common,prior,verifier,non_r),"non_R_rng_forbidden"))
rng_fixture = b"\x42" * 32  # fixed synthetic bytes, no seed draw
assert policy_rng_commitment(rng_fixture) == digest(b"marketworld-random-control-v1\x00seed-commitment\x00"+rng_fixture)
base={"argv":["python","-I","-B","reference_ar.py","--policy","r"],
      "environment_keys":sorted(_BASE_ENV_KEYS | {R_POLICY_SEED_ENV,R_POLICY_COMMITMENT_ENV})}
validate_role_invocation_descriptor("R",base)
denied.append(refuses(lambda: validate_role_invocation_descriptor("A",base),"wrong_role_invocation"))
denied.append(refuses(lambda: validate_role_invocation_descriptor("R",{**base,"environment_keys":sorted(_BASE_ENV_KEYS)}),"R_rng_keys_missing"))
denied.append(refuses(lambda: validate_role_invocation_descriptor("H",{**base,"argv":["python","-I","-B","sdk.py","--policy","hold"]}),"hold_rng_keys_forbidden"))

def launch(aid):
    row = roster.row(aid)
    return {"version":"bound-blind-actual-launch-retention-v1","roster_sha256":roster.expected_sha256,
            "arm_id":aid, **{k:row[k] for k in ("execution_sha256","client_binding_sha256","sdk_artifact_sha256",
                   "participant_artifact_sha256","invocation_sha256","private_policy_rng_commitment","transport_commitment","admission_commitment")},
            "actual_process_identity_sha256":h(aid+"process"),"isolation_evidence_sha256":h(aid+"isolation"),"launched_at_ns":1}

def payload(r):
    return {"receipt":r,"receipt_sha256":digest(canonical(r))}

def event(records, kind, p):
    previous = digest(records[-1]) if records else ZERO_HEAD
    return _event(roster,len(records)+1,previous,kind,p)

def replay(records):
    return replay_census(roster,records,digest(records[-1]) if records else ZERO_HEAD)

invalid = event([], "launched", payload(launch("seed-01:A")))
denied.append(refuses(lambda: replay([invalid]),"active_before_control_pair"))
H = launch("seed-01:H")
first = event([], "launched", payload(H))
assert "seed-01:H" in replay([first]).launches
dup = event([first],"launched",payload(H))
denied.append(refuses(lambda: replay([first,dup]),"duplicate_arm"))
later = event([first],"launched",payload(launch("seed-02:H")))
denied.append(refuses(lambda: replay([first,later]),"later_block_early_launch"))
ret = {"version":"bound-blind-actual-outcome-retention-v1","roster_sha256":roster.expected_sha256,
       "arm_id":"seed-01:H","launch_receipt_sha256":digest(canonical(H)),
       "actual_process_identity_sha256":H["actual_process_identity_sha256"],"process_exit_code":1,
       "process_terminated":True,"outcome_kind":"failure-retained",
       "outcome_evidence_file":"private-operator-failure.json","outcome_evidence_sha256":h("fixture-failure"),
       "artifact_inventory_sha256":h("fixture-inventory")}
second = event([first],"retained",payload(ret))
assert replay([first,second]).stop_reason == "retained-failure-pending-independent-verification"
nextarm = event([first,second],"launched",payload(launch("seed-01:H0")))
denied.append(refuses(lambda: replay([first,second,nextarm]),"retained_failure_blocks_launch"))
denied.append(refuses(lambda: _seal_record(roster,replay([first,second])),"retained_not_independently_verified_cannot_seal"))
forged = event([first,second],"independent-arm",payload({"verified":True}))
denied.append(refuses(lambda: replay([first,second,forged]),"absent_independent_verifier_rejects_forged_flag"))
denied.append(refuses(lambda: replay_census(roster,[first],ZERO_HEAD),"external_head_mismatch"))
abort = {"version":"bound-blind-owner-safe-abort-v1","roster_sha256":roster.expected_sha256,
         "previous_census_head_sha256":ZERO_HEAD,"reason":"operator-abort","burn_unlaunched":True}
abort_event = event([],"abort-requested",payload(abort))
sealed = _seal_record(roster,replay([abort_event]))
assert len(sealed["abandoned_arm_ids"]) == 40 and not sealed["positive_scientific_research_gate"]
assert sealed["reserved_burned_seed_reuse_registry_sha256"] == roster.record()["reserved_burned_seed_reuse_registry_sha256"]
seal_event = event([abort_event],"sealed",sealed)
denied.append(refuses(lambda: replay([abort_event,seal_event,event([abort_event,seal_event],"launched",payload(H))]),"sealed_abort_never_resumes"))
# Threshold arithmetic only using PRIVATE direct internal fixture state. This
# bypass is not a public verification path and creates no verified event.
arithmetic = _Census()
for r in rows:
    aid=r["arm_id"]
    arithmetic.launches[aid]=({},h(aid+"launch"))
    arithmetic.retained[aid]=({},h(aid+"retained"))
    arithmetic.verified[aid]=({"verdict":"valid-terminal"},h(aid+"verified-fixture"))
for slot in range(8):
    arithmetic.pairs[slot]=({"semantic_pre_effect_equal":True},h(str(slot)+"pair"))
    arithmetic.metrics[slot]=({"market_response_verdict":"success" if slot<7 else "non-success",
                              "decision_value_verdict":"success" if slot<7 else "non-success"},h(str(slot)+"metric"))
assert _seal_record(roster,arithmetic)["positive_scientific_research_gate"] is True
arithmetic.metrics.pop(7)
denied.append(refuses(lambda: _seal_record(roster,arithmetic),"seven_blocks_cannot_positive_seal"))
print({"scope":"pure dummy commitments + arithmetic only; no real seeds, registry, verifier or market",
       "denied":denied,"empty_abort_abandoned":40,"complete_40_8_math_only":True})
