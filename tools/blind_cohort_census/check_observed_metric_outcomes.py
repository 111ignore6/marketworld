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
plan_hashes = [h(f"synthetic-metric-plan-{i}") for i in range(8)]
roster_raw = canonical(_roster_record(common, prior, verifier, rows, plan_hashes))
roster = BlindCohortRosterV1(roster_raw, digest(roster_raw), common, prior, verifier)


from marketworld.scenarios.blind_cohort_census import (METRIC_RECEIPT_VERSION, ARM_RECEIPT_VERSION,
    _metric_verified_record,_arm_verified_record,_metric_stop_reason,_metric_counts)
from marketworld.scenarios.blind_control_terminal_gate import classify_verified_blind_active_execution
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from types import SimpleNamespace

# Exact old contradiction reproduced as boolean expression; source old archived RED.
old_rows=[{"market_response_verdict":"unresolved","decision_value_verdict":"success"}]+[
          {"market_response_verdict":"success","decision_value_verdict":"success"} for _ in range(7)]
assert any("unresolved" in (v["market_response_verdict"],v["decision_value_verdict"]) for v in old_rows)
assert not all(v["market_response_verdict"]!="unresolved" and v["decision_value_verdict"]!="unresolved" for v in old_rows)
print("original barrier would stop after a single observed support gap despite seven successes")

def metric(slot,market="success",decision="success"):
    mr={"success":"paid-vwap-material-concordance","non-success":"paid-vwap-below-or-opposite-materiality",
        "observed-support-unresolved":"missing-common-paid-target-day-support","infrastructure-unresolved":"independent-metric-evidence-unresolved"}
    dr={"success":"cash-return-gap-at-least-10bp","non-success":"nonflat-or-unsupported-cash-endpoint",
        "infrastructure-unresolved":"independent-metric-evidence-unresolved"}
    ids={k:f"seed-{slot+1:02d}:{k}" for k in ARMS}
    return {"version":METRIC_RECEIPT_VERSION,"roster_sha256":roster.expected_sha256,"verifier_identity":verifier.record(),
        "seed_slot":slot,"seed_commitment":roster.row(ids["H"])["seed_commitment"],
        "metric_protocol_sha256":metric_protocol,"metric_plan_sha256":plan_hashes[slot],
        "pair_verifier_evidence_sha256":h("pair"+str(slot)),"arm_verifier_evidence_sha256":{k:h(ids[k]+"verification") for k in ARMS},
        "market_response_verdict":market,"decision_value_verdict":decision,
        "market_response_reason":mr[market],"decision_value_reason":dr[decision],
        "actual_metric_evidence_sha256":h("metric"+str(slot))}
metric_protocol=common.expected_metric_protocol_sha256
valid={r["arm_id"]: h(r["arm_id"]+"verification") for r in rows}
pairs={i:h("pair"+str(i)) for i in range(8)}
gap=metric(0,"observed-support-unresolved")
assert _metric_verified_record(roster,gap,valid,pairs)==0
assert _metric_stop_reason({0:(gap,h("gap"))}) is None
bad={**gap,"metric_plan_sha256":plan_hashes[1]}
print(refuses(lambda:_metric_verified_record(roster,bad,valid,pairs),"wrong block metric plan rejected"))
bad={**gap,"market_response_reason":"paid-vwap-material-concordance"}
print(refuses(lambda:_metric_verified_record(roster,bad,valid,pairs),"contradictory reason rejected"))
bad={**gap,"decision_value_verdict":"observed-support-unresolved","decision_value_reason":"missing-common-paid-target-day-support"}
print(refuses(lambda:_metric_verified_record(roster,bad,valid,pairs),"nonflat decision cannot reclassify as unresolved support"))
bad={**gap,"market_response_verdict":"unresolved"}
print(refuses(lambda:_metric_verified_record(roster,bad,valid,pairs),"old ambiguous unresolved status rejected"))
# Arithmetic seal fixture only, not independent receipt adjudication or actual market.
state=_Census()
for arm in valid:
    state.attempts[arm]=({},h(arm+"attempt"));state.launches[arm]=({},h(arm+"launch"))
    state.retained[arm]=({},h(arm+"retained"));state.verified[arm]=({"verdict":"valid-terminal"},valid[arm])
state.pairs={i:({"semantic_pre_effect_equal":True},pairs[i]) for i in range(8)}
state.metrics={i:(gap if i==0 else metric(i),h("m"+str(i))) for i in range(8)}
state.stop_reason=_metric_stop_reason(state.metrics)
seal=_seal_record(roster,state)
assert seal["complete_all_40_and_8"] and seal["positive_scientific_research_gate"]
assert seal["valid_metric_blocks"]==8 and seal["resolved_metric_blocks"]==7 and seal["registered_metric_blocks"]==8
assert seal["market_response_successes"]==7 and seal["endpoint_status_counts"]["market_response"]["observed-support-unresolved"]==1
print("one observed support gap + seven successes, valid 8 denominator, positive gate arithmetic")
state.metrics[1]=(metric(1,"non-success"),h("m1"))
state.stop_reason=_metric_stop_reason(state.metrics)
assert state.stop_reason=="predeclared-futility-two-valid-non-success" and not _seal_record(roster,state)["positive_scientific_research_gate"]
print("support gap + one other valid non-success triggers futility")
state.metrics[1]=(metric(1,"infrastructure-unresolved"),h("m1"))
state.stop_reason=_metric_stop_reason(state.metrics)
assert state.stop_reason=="verified-metric-infrastructure-unresolved" and not _seal_record(roster,state)["complete_all_40_and_8"]
print("actual infra unresolved halts and cannot count valid complete")

# Actual exact active receipt gate shape using synthetic pinned arithmetic, no DB or process.
def receipt(arm, outcome, fills, fees, positive, turnover, carry, cash, flat):
    r=roster.row(arm); retain={"artifact_inventory_sha256":h("inv"),"outcome_evidence_sha256":h("out"),
                              "outcome_kind":"terminal-retained"}
    v={"version":ARM_RECEIPT_VERSION,"roster_sha256":roster.expected_sha256,"verifier_identity":verifier.record(),
       "arm_id":arm,"execution_sha256":r["execution_sha256"],"private_policy_rng_commitment":r["private_policy_rng_commitment"],
       "launch_receipt_sha256":h("launch"),"retained_receipt_sha256":h("retained"),
       "artifact_inventory_sha256":retain["artifact_inventory_sha256"],"outcome_evidence_sha256":retain["outcome_evidence_sha256"],
       "verdict":"valid-terminal","actual_process_terminated":True,"independent_process_scope_sha256":h("process"),
       "independent_http_transcript_sha256":h("http"),"actual_terminal_receipt_sha256":h("terminal"),"actual_db_sha256":h("db"),
       "actual_decisions":180,"actual_market_windows":720,"actual_entrant_actions":0 if arm.endswith(":H") else 2,
       "actual_entrant_party_fills":fills,"actual_entrant_paid_fee_minor":fees,"positive_paid_receipts":positive,
       "actual_fully_flat":flat,"actual_cash_only_pnl_minor":cash-100000000 if flat else None,"failure_evidence_sha256":None,
       "actual_execution_outcome":outcome,"actual_own_turnover_minor":turnover,"actual_own_fee_remainder":carry,
       "actual_initial_cash_minor":100000000,"actual_settled_cash_minor":cash,"actual_normalized_trade_count":43}
    return v,retain
def check(v,r):return _arm_verified_record(roster,v,h("launch"),h("retained"),r)
for vals in (("seed-01:H","control-explicit-hold",0,0,0,0,0,100000000,True),
             ("seed-01:A","active-no-own-fills",0,0,0,0,0,100000000,True),
             ("seed-01:A","active-no-own-fills",0,0,0,0,0,100000000,False),
             ("seed-01:A","active-own-fills-zero-paid-fee",1,0,0,1000,5000,99999000,False),
             ("seed-01:A","active-positive-paid-fee",1,1,1,2000,0,99997999,False)):
    v,r=receipt(*vals); assert check(v,r)==vals[0]
print("control and three active execution outcomes distinguish valid zero-paid, carry-only and actual paid")
v,r=receipt("seed-01:A","active-no-own-fills",0,0,0,0,0,99999000,False)
print(refuses(lambda:check(v,r),"no-fill cash changed rejected"))
v,r=receipt("seed-01:A","active-own-fills-zero-paid-fee",1,0,0,1000,0,99999000,False)
print(refuses(lambda:check(v,r),"carry-only invalid exact turnover/fee identity rejected"))
# Independent formerly passing impossible ARM receipt shapes, before metric gate.
v,r=receipt("seed-01:A","active-own-fills-zero-paid-fee",2,0,0,3,15,100100000,True)
print(refuses(lambda:check(v,r),"microscopic turnover cannot support large settled gain"))
v,r=receipt("seed-01:A","active-positive-paid-fee",1,1,1,2000,0,100000001,True)
print(refuses(lambda:check(v,r),"one own fill cannot return to fully flat cash-only opening"))
v,r=receipt("seed-01:A","active-positive-paid-fee",2,1,1,2000,0,100000000,True)
v["actual_entrant_actions"]=0
print(refuses(lambda:check(v,r),"zero own actions cannot have positive own fills"))
v,r=receipt("seed-01:A","active-no-own-fills",0,0,0,0,0,100000000,False)
v["actual_entrant_actions"]=0
print(refuses(lambda:check(v,r),"zero own actions cannot have nonflat holdings/orders/reserves"))
v,r=receipt("seed-01:A","active-positive-paid-fee",2,1,1,2000,0,100000000,True)
v["actual_normalized_trade_count"]=0
print(refuses(lambda:check(v,r),"own fills cannot exceed normalized all-party trade count"))
# Genuine zero-action flat active, no-fill nonflat with resting actions,
# carry-only small fills and own fill multiplicity continue to pass.
v,r=receipt("seed-01:A","active-no-own-fills",0,0,0,0,0,100000000,True)
v["actual_entrant_actions"]=0;assert check(v,r)=="seed-01:A"
v,r=receipt("seed-01:A","active-own-fills-zero-paid-fee",2,0,0,3,15,100000001,True)
assert check(v,r)=="seed-01:A"
v,r=receipt("seed-01:A","active-positive-paid-fee",3,1,1,2000,0,99997999,False)
v["actual_entrant_actions"]=1;assert check(v,r)=="seed-01:A"
print("legitimate zero-action flat, microscopic carry-only and passive multiplicity preserved")
# Actual host classifier, synthetic typed prepared object and exact per-cut zero data.
p=object.__new__(PreparedBlindArmGenesisV1)
object.__setattr__(p,"arm",SimpleNamespace(is_control=False))
object.__setattr__(p,"fee",SimpleNamespace(genesis=lambda:SimpleNamespace(participants=[SimpleNamespace(participant_id="entrant",cash_minor=100000000,positions={})]),config=SimpleNamespace(fee_bps=5)))
zero={"verified_own_receipts":0,"positive_paid_receipts":0,"actual_entrant_paid_fee_minor":0,"actual_entrant_remainder":0}
rr={"settled_cash_minor":100000000,"paid_fees_minor":0,"paid_turnover_minor":0,"actual_fee_remainder":0,"positions_and_prints":[]}
risk={"actual_paid_settlement":{"cash_minor":100000000,"positions":{},"paid_fees_minor":0,"paid_turnover_minor":0,"fee_remainder":0},"rows":[dict(rr) for _ in range(721)]}
terminal={"paid_fee_minor":0,"fee_remainder":0,"initial_cash_minor":100000000,"settled_cash_minor":100000000,
          "positions":{},"fully_flat":False,"actual_cash_only_pnl_minor":None}
page=SimpleNamespace(own_cash_minor=100000000,own_fee_remainder=0,own_cumulative_paid_fee_minor=0,receipts=())
pages=[(page,) for _ in range(181)]
assert classify_verified_blind_active_execution(p,zero,actual_live_page_groups=pages,independent_risk=risk,actual_terminal_settlement=terminal)=="active-no-own-fills"
risk["rows"][10]["settled_cash_minor"]-=1
print(refuses(lambda:classify_verified_blind_active_execution(p,zero,actual_live_page_groups=pages,independent_risk=risk,actual_terminal_settlement=terminal),"no-fill earlier own cut cash contradiction rejected"))
print("Pure source arithmetic/actual function tests only; no real generator, seed draw, process, DB, independent study or market.")
