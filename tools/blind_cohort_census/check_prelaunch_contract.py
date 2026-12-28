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
fixture_metric_plans = [h(f"fixture-metric-plan-{i}") for i in range(8)]
roster_raw = canonical(_roster_record(common, prior, verifier, rows, fixture_metric_plans))
roster = BlindCohortRosterV1(roster_raw, digest(roster_raw), common, prior, verifier)

def payload(r): return {"receipt":r,"receipt_sha256":digest(canonical(r))}
def event(records,kind,p): return _event(roster,len(records)+1,digest(records[-1]) if records else ZERO_HEAD,kind,p)
def replay(records): return replay_census(roster,records,digest(records[-1]) if records else ZERO_HEAD)
def intent(arm, head):
    row=roster.row(arm)
    return {"version":"bound-blind-prelaunch-attempt-v1","roster_sha256":roster.expected_sha256,
            "burn_reservation_sha256":h("fixture lane burn"),"raw_material_reservation_sha256":h("fixture common material burn"),
            "previous_census_head_sha256":head,"arm_id":arm,
            **{k:row[k] for k in ("execution_sha256","client_binding_sha256","admission_commitment")},
            "private_artifact_root_sha256":h(arm+"root"),"supervisor_artifact_sha256":h("fixture supervisor")}
def launch(arm, attempt):
    row=roster.row(arm)
    return {"version":"bound-blind-actual-launch-retention-v1","roster_sha256":roster.expected_sha256,
            "arm_id":arm, **{k:row[k] for k in ("execution_sha256","client_binding_sha256","sdk_artifact_sha256",
                   "participant_artifact_sha256","invocation_sha256","private_policy_rng_commitment","transport_commitment","admission_commitment")},
            "actual_process_identity_sha256":h(arm+"process"),"isolation_evidence_sha256":h(arm+"isolation"),
            "launched_at_ns":1,"attempt_intent_sha256":digest(canonical(attempt))}
arm="seed-01:H"
attempt=intent(arm,ZERO_HEAD)
before=event([], "launched", payload(launch(arm,attempt)))
print(refuses(lambda:replay([before]),"actual launch without durable intent denied"))
first=event([], "attempt-reserved", payload(attempt))
state=replay([first]); assert arm in state.attempts and not state.launches
print(refuses(lambda:replay([first,event([first],"attempt-reserved",payload(intent(arm,digest(first))))]),"crash after reserve: same arm never retried"))
print(refuses(lambda:replay([first,event([first],"attempt-reserved",payload(intent("seed-01:H0",digest(first))))]),"crash after reserve: other arm blocked"))
print(refuses(lambda:replay([first,event([first],"attempt-reserved",payload(intent("seed-01:H0",ZERO_HEAD)))]),"stale intent head denied"))
print(refuses(lambda:_seal_record(roster,state),"unrecorded crash cannot be abandoned as seal/reveal"))
bad=launch(arm,attempt); bad["attempt_intent_sha256"]=h("wrong")
print(refuses(lambda:replay([first,event([first],"launched",payload(bad))]),"mismatched attempt receipt denied"))
second=event([first],"launched",payload(launch(arm,attempt)))
assert replay([first,second]).launches[arm][0]["attempt_intent_sha256"]==digest(canonical(attempt))
print(refuses(lambda:replay([first,second,event([first,second],"launched",payload(launch(arm,attempt)))]),"repeat launch denied"))
from marketworld.scenarios.blind_raw_material_burn import material_fingerprint, merge_raw_material_fingerprints, material_registry_bytes
# fixed synthetic byte strings only; actual no seeded market or registry side effects
fixed=[bytes([i+1])*32 for i in range(24)]
shared=[material_fingerprint(x) for x in fixed]
assert len(merge_raw_material_fingerprints((),shared))==24
assert seed_reuse_commitment(int.from_bytes(b"\x88"*32,"big")) != policy_rng_commitment(b"\x88"*32)
same=list(shared); same[5]=same[0]
print(refuses(lambda:merge_raw_material_fingerprints((),same),"cross-slot market/R same raw material denied"))
print(refuses(lambda:merge_raw_material_fingerprints((shared[0],),shared),"same raw material burned in prior lane denied"))
print("Pure replay/transition and shared-material union only; no real private seed draw, process, market or filesystem.")

# Fault injection of exact host-entry method, storage emulated without filesystem writes.
# A completed write followed by exception must keep the exclusive path consumed.
import marketworld.scenarios.blind_cohort_census as cc
from pathlib import Path
class FixtureDirectory:
    def __init__(self,name):self.name=name
    def __truediv__(self,name):return FixtureDirectory(self.name+"/"+name)
    def is_symlink(self):return False
    def is_junction(self):return False
    def is_dir(self):return True
frozen_output=Path("synthetic-nonexistent-output-no-io")
fixture_intent=intent(arm,ZERO_HEAD)
fixture_intent["private_artifact_root_sha256"]=cc._census_path_commitment(frozen_output)
fixture_event=event([], "attempt-reserved", payload(fixture_intent))
fixture_head=digest(fixture_event); fixture_sha=digest(canonical(fixture_intent))
fixture_state=replay([fixture_event])
journal=object.__new__(cc.BlindCohortJournalV1)
journal.root=FixtureDirectory("synthetic-operator-root")
journal.roster=roster
journal.reservation_sha256=fixture_intent["burn_reservation_sha256"]
journal.raw_material_reservation_sha256=fixture_intent["raw_material_reservation_sha256"]
old_snapshot,old_exclusive=cc.BlindCohortJournalV1.snapshot,cc._exclusive
stored={}
def fixture_snapshot(self,head):
    assert head==fixture_head
    return fixture_state
def crash_after_exclusive(path,raw):
    if path.name in stored: raise FileExistsError("synthetic exclusive file remains after crash")
    stored[path.name]=raw
    raise OSError("synthetic crash after durable exclusive write")
cc.BlindCohortJournalV1.snapshot=fixture_snapshot
cc._exclusive=crash_after_exclusive
try:
    try:journal.claim_host_entry(fixture_head,arm_id=arm,attempt_intent_sha256=fixture_sha,output=frozen_output)
    except OSError as e: assert "after durable" in str(e) and len(stored)==1
    else:raise AssertionError("injected crash ignored")
    try:journal.claim_host_entry(fixture_head,arm_id=arm,attempt_intent_sha256=fixture_sha,output=frozen_output)
    except FileExistsError: print("fault injection: exact host-entry claim cannot retry after simulated durable-write crash")
    else:raise AssertionError("duplicate host-entry claim unexpectedly accepted")
finally:
    cc.BlindCohortJournalV1.snapshot=old_snapshot;cc._exclusive=old_exclusive
print("Claim failure test emulated exclusive persistence; native filesystem crash/ACL remains untested.")
