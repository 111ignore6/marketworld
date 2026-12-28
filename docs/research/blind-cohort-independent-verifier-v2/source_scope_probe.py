"""Focused source-only receipt and opaque-boundary checks; no native arm."""
from __future__ import annotations
import argparse
import copy
import hashlib
from pathlib import Path

SHA="c78151952f41ad887adef248c5cca3a3957047d724e6c59260a8538313ebd3c9"

def probe(source):
    assert hashlib.sha256(source).hexdigest()==SHA
    ns={"__name__":"_blind_verifier_probe","__file__":"blind_cohort_independent_verify_v1.py"}
    exec(compile(source,"blind_cohort_independent_verify_v1.py","exec"),ns)
    reject=ns["Reject"];D=ns["digest"]
    def deny(label,fn):
        try:fn()
        except reject as e:print(label+": "+str(e))
        else:raise AssertionError(label)
    p={"arm_id":"seed-01:H0","arm_kind":"H0","execution_sha256":"1"*64,
       "client_binding_sha256":"2"*64,"sdk_artifact_sha256":"3"*64,"participant_artifact_sha256":"4"*64,
       "invocation_sha256":"5"*64,"private_policy_rng_commitment":None,"transport_commitment":"6"*64,
       "admission_commitment":"7"*64}
    roster="8"*64
    launch={"version":"bound-blind-actual-launch-retention-v1","roster_sha256":roster,
        **{k:p[k] for k in ("arm_id","execution_sha256","client_binding_sha256","sdk_artifact_sha256",
        "participant_artifact_sha256","invocation_sha256","private_policy_rng_commitment",
        "transport_commitment","admission_commitment")},
        "actual_process_identity_sha256":"9"*64,"isolation_evidence_sha256":"a"*64,"launched_at_ns":2,
        "attempt_intent_sha256":"e"*64}
    retained={"version":"bound-blind-actual-outcome-retention-v1","roster_sha256":roster,"arm_id":p["arm_id"],
              "launch_receipt_sha256":D(launch),"actual_process_identity_sha256":launch["actual_process_identity_sha256"],
              "process_exit_code":0,"process_terminated":True,"outcome_kind":"terminal-retained",
              "outcome_evidence_file":"private-blind-arm-sealed-evidence.json","outcome_evidence_sha256":"b"*64,
              "artifact_inventory_sha256":"c"*64}
    ns["receipt_scope"](roster,p,launch,retained)
    wrong={**launch,"execution_sha256":"d"*64}
    deny("changed execution identity",lambda:ns["receipt_scope"](roster,p,wrong,retained))
    wrong={**retained,"launch_receipt_sha256":"d"*64}
    deny("wrong retained launch anchor",lambda:ns["receipt_scope"](roster,p,launch,wrong))
    wrong={**retained,"outcome_kind":"failure-retained"}
    deny("failure cannot name qualified success outcome",lambda:ns["receipt_scope"](roster,p,launch,wrong))
    ns["no_private_plan_fields"]({"seed_commitment":"1"*64,"private_core_commitment":{"common_commitment":"2"*64}})
    deny("nested raw seed in public contract",lambda:ns["no_private_plan_fields"]({"nested":[{"seed":1}]}))
    deny("private control label in public identity",lambda:ns["no_private_plan_fields"]({"arm_kind":"H0"}))
    missing_attempt={k:v for k,v in launch.items() if k!="attempt_intent_sha256"}
    deny("missing durable prelaunch intent",lambda:ns["receipt_scope"](roster,p,missing_attempt,retained))
    altered_attempt={**launch,"attempt_intent_sha256":"f"*64}
    deny("changed prelaunch intent invalidates exact launch anchor",
         lambda:ns["receipt_scope"](roster,p,altered_attempt,retained))
    no_native={**retained,"process_terminated":False}
    deny("live/nonterminated process cannot be retained",lambda:ns["receipt_scope"](roster,p,launch,no_native))
    print("Exact source compiled. Only synthetic boundary receipts/fields; no client, native process, market, DB, actual arm or pair proof.")

def main():
    p=argparse.ArgumentParser();p.add_argument("--verifier",type=Path,required=True)
    a=p.parse_args();probe(a.verifier.read_bytes())

if __name__=="__main__":
    main()
