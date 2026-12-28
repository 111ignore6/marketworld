"""Pure source compatibility checks. No market, database or provider snapshot."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import json

from marketworld.evaluation.fee_settlement_trace_v2 import (
    FeeAccountStateV2, FeeSettlementCutV2, FeeTraceIdentityV2, PROVENANCE,
)
from marketworld.evaluation.intraday_bound_quote_risk_v2 import (
    BoundQuoteRiskPolicyV2, ExitDepth, _CutLocation, _collect_locations,
    _require_cut_identity, _require_risk_execution, _require_trace_identity,
    project_exit, replay_fee_bound_quote_risk_v2, risk_execution_identity,
)
from marketworld.evaluation.intraday_independent_valuation_research import digest
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.sqlite import StorageError
from marketworld.runs.checkpoint import config_fingerprint

def deny(fn):
    try:
        fn()
    except (ValueError, StorageError):
        return True
    raise AssertionError("mismatch accepted")

def ctx(duration=133):
    m=FeePolicyInitManifestV2.model_validate({
        "schema_version":2,"fee_policy":"account-carry-fee-v1",
        "genesis":{"run_id":"risk-bound-pure","seed":4,"duration_ticks":duration,"fee_bps":5,
            "equity_sample_interval_ticks":1,
            "instruments":[{"instrument_id":"F01","name":"F01","initial_price_ticks":5000},
                           {"instrument_id":"F02","name":"F02","initial_price_ticks":5000}],
            "participants":[{"participant_id":"entrant","cash_minor":100000000},
                            {"participant_id":"maker","cash_minor":100000000,"positions":{"F01":10000,"F02":10000}}]}
    })
    e=build_fee_execution_edition(m,economic_plan_sha256="1"*64,actual_source_sha256="2"*64)
    manifest,edition=canonical_manifest(m),canonical_edition(e)
    return PreparedFeeExecution(manifest,edition,sha256(edition).hexdigest(),"1"*64,"2"*64)

context=ctx()
policy=BoundQuoteRiskPolicyV2(120,12,4,500,4,100)
execution=risk_execution_identity(context,"entrant",policy)
exec_sha=digest(execution)
assert _require_risk_execution(context,"entrant",policy,policy.commitment,exec_sha)==execution
negatives={}
for name,fn in {
    "legacy_offset":lambda:BoundQuoteRiskPolicyV2(0,12,4,500,4,100),
    "legacy_fee_policy":lambda:replace(policy,fee_policy="per-fill-floor-v1"),
    "unknown_fee_denominator":lambda:replace(policy,fee_denominator=1000),
    "wrong_stride":lambda:replace(policy,decision_stride=6),
    "non_divisible_windows":lambda:replace(policy,market_windows=13),
    "wrong_duration":lambda:risk_execution_identity(ctx(137),"entrant",policy),
    "naked_genesis":lambda:risk_execution_identity(context.genesis(),"entrant",policy),
    "wrong_entrant":lambda:risk_execution_identity(context,"unknown",policy),
    "wrong_risk_sha":lambda:_require_risk_execution(context,"entrant",policy,"0"*64,exec_sha),
    "wrong_execution_sha":lambda:_require_risk_execution(context,"entrant",policy,policy.commitment,"0"*64),
}.items(): negatives[name]=deny(fn)
# Assert the public research wrapper rejects its identity BEFORE opening a provider/DB.
with patch("marketworld.evaluation.intraday_bound_quote_risk_v2.FeeSettlementTraceV2",
           side_effect=AssertionError("provider/DB opened before invalid commitment")):
    negatives["pre_io_wrong_identity"]=deny(lambda:replay_fee_bound_quote_risk_v2(
        Path("never-open"),context,"entrant",policy,
        expected_risk_policy_sha256="0"*64,expected_risk_execution_sha256=exec_sha))

# Pure prospective exit arithmetic; not live bids, fills or fee evidence.
first=project_exit((ExitDepth("F01",10000,False,((4896,1,999),)),),5,9000)
assert first["counterfactual_fee_minor"]==2446 and first["hypothetical_final_remainder"]==4520
assert first["positions"][0]["residual_unsold_quantity"]==9001 and not first["fully_immediately_executable"]
assert first==project_exit((ExitDepth("F01",10000,False,((4896,1,999),)),),5,9000)
books=(ExitDepth("F02",1,False,((5267,1,1),)),ExitDepth("F01",1,False,((1972,2,1),)))
cross=project_exit(books,5,0)
assert cross["counterfactual_fee_minor"]==3 and cross["hypothetical_final_remainder"]==6195
assert cross["positions"][0]["hypothetical_remainder_after"]==9860
assert cross["positions"][1]["hypothetical_remainder_before"]==9860
assert cross==project_exit(tuple(reversed(books)),5,0) and cross["fully_immediately_executable"]
halted=project_exit((ExitDepth("F01",4,True,((5000,1,4),)),),5,7)
assert halted["counterfactual_fee_minor"]==0 and halted["hypothetical_final_remainder"]==7

# Synthetic immutable typed cut identity, not an actual verified provider result.
identity=FeeTraceIdentityV2(context.config.run_id,context.config.fee_execution_binding,
    config_fingerprint(context.config),context.expected_actual_source_sha256,
    context.expected_economic_plan_sha256,context.config.fee_policy,5,10000,500,"e"*64)
_require_trace_identity(identity,context,500,"e"*64)
location=_CutLocation(231,"a"*64,125)
accounts=(FeeAccountStateV2("entrant",49974988,(("F01",10000),),9000,25004,50009800,0,()),
          FeeAccountStateV2("maker",149974988,(),9000,25004,50009800,0,()))
cut=FeeSettlementCutV2(231,"a"*64,125,identity.fee_execution_binding,identity.bound_config_fingerprint,
    identity.fee_policy,5,10000,accounts,50008,"b"*64,4,3,(230,0),"c"*64,"d"*64)
def gate(c):
    _require_cut_identity(c,identity,location,{"entrant","maker"},3,(230,0))
gate(cut)
for name,mutated in {
    "wrong_cut_seq":replace(cut,sequence=230),
    "wrong_cut_tick":replace(cut,tick=126),
    "wrong_cut_event_hash":replace(cut,event_hash_sha256="f"*64),
    "wrong_cut_config":replace(cut,bound_config_fingerprint="f"*64),
    "wrong_cut_policy":replace(cut,fee_policy="per-fill-floor-v1"),
    "wrong_cut_rate":replace(cut,fee_bps=6),
    "wrong_cut_denominator":replace(cut,fee_denominator=1000),
    "wrong_cut_account_scope":replace(cut,accounts=(accounts[0],)),
    "invalid_remainder":replace(cut,accounts=(replace(accounts[0],fee_remainder=10000),accounts[1])),
    "wrong_cut_fee_pool":replace(cut,system_fee_revenue_minor=50007),
    "wrong_paid_cursor":replace(cut,last_settlement_cursor=(231,0)),
    "wrong_trade_count":replace(cut,trade_count=2),
}.items(): negatives[name]=deny(lambda m=mutated:gate(m))
for name,mutated in {
    "wrong_source":replace(identity,actual_source_sha256="4"*64),
    "wrong_economic_plan":replace(identity,economic_plan_sha256="4"*64),
    "wrong_head_hash":replace(identity,verified_head_sha256="4"*64),
    "wrong_head_sequence":replace(identity,verified_head_sequence=499),
}.items(): negatives[name]=deny(lambda m=mutated:_require_trace_identity(m,context,500,"e"*64))

# Exact close cut mechanics over synthetic timeline metadata only (no engine or fee reducer).
events=[]
def event(tick,kind,payload):
    sequence=len(events)+1
    events.append({"sequence":sequence,"tick":tick,"event_type":kind,"payload":payload,
                   "event_hash":sequence.to_bytes(32,"big")})
event(0,"run_created",{})
event(0,"start",{})
for tick in range(1,policy.end+2):
    event(tick,"advance",{"until_tick":tick,"max_events":None})
    if tick==125:
        event(tick,"submit_order",{})
        event(tick,"checkpoint_created",{})
class FakeSequence:
    def iter_timeline(self,_run_id,*,include_trades):
        assert not include_trades
        return iter(events)
timeline_identity=replace(identity,verified_head_sequence=len(events),verified_head_sha256=events[-1]["event_hash"].hex())
locations=_collect_locations(FakeSequence(),context.config.run_id,policy,timeline_identity)
assert [l.tick for l in locations]==list(range(120,134))
assert events[locations[5].sequence-1]["event_type"]=="checkpoint_created" # close125, not next advance
assert locations[-1].sequence==len(events)
print(json.dumps({"pure_only":True,"new_db_market_or_provider_snapshot":False,
                  "policy_sha256":policy.commitment,"risk_execution_sha256":exec_sha,
                  "negative_gates":sorted(negatives),
                  "projection_999":first,"cross_symbol_projection":cross,
                  "synthetic_selected_grid_ticks":[l.tick for l in locations]},
                 sort_keys=True,indent=2))
