"""Stage B0 deterministic private known-engineering input freeze, no market/DB.

Only safe digests are output. Retain private canonical files operator-only;
regenerate exact same files under separate actual workflow and compare external
approved digests. No automatic launch or self-approval.
"""
from __future__ import annotations
import argparse
import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from marketworld.scenarios.bound_admission_bridge import derive_bound_admission_records, prepare_bound_admission
from marketworld.scenarios.bound_policy_core import PolicyPlanCore, build_private_core_bytes, fixed_world_config, regenerate_precommit_fee_bytes, prepare_policy_genesis
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
from marketworld.scenarios.network_world import generate_nominal_physical_world
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, verify_runtime_source_lock_v1

def sha(raw:bytes)->str:return sha256(raw).hexdigest()

def main()->None:
    p=argparse.ArgumentParser()
    p.add_argument("bundle",type=Path);p.add_argument("private_output",type=Path);p.add_argument("safe_output",type=Path)
    p.add_argument("--source-lock-sha",required=True);p.add_argument("--stimulus",type=Path,required=True)
    p.add_argument("--stimulus-sha",required=True);p.add_argument("--seed",type=int,required=True)
    x=p.parse_args()
    if x.seed!=314159265:raise ValueError("only predeclared public known engineering seed")
    if x.stimulus_sha!="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5":
        raise ValueError("only exact known demo stimulus manifest")
    expected=ExpectedRuntimeArtifactsV1(**json.loads((x.bundle/"expected-artifacts.json").read_bytes()))
    host=list((x.bundle/"host").glob("*.whl"))
    if len(host)!=1:raise ValueError("exactly one host wheel")
    artifacts=RuntimeArtifactsV1(x.bundle/"source.zip",host[0],x.bundle/"wheelhouse",x.bundle/"runtime-win-cp312-hashes.txt")
    lock=(x.bundle/"runtime-source-lock.json").read_bytes()
    admission=verify_runtime_source_lock_v1(lock,x.source_lock_sha,artifacts=artifacts,expected_artifacts=expected)
    stimulus_bytes=x.stimulus.read_bytes()
    stimulus=ExamStimulusPlan.from_bytes(stimulus_bytes,x.stimulus_sha)
    config=fixed_world_config(x.seed)
    baseline=generate_nominal_physical_world(config).ledger_sha256
    core_bytes=build_private_core_bytes(config,stimulus,nominal_baseline_ledger_sha256=baseline,
        source_lock_sha256=x.source_lock_sha,source_artifacts=expected)
    core_sha=sha(core_bytes)
    core=PolicyPlanCore(core_bytes,core_sha,x.source_lock_sha,expected)
    manifest,edition=regenerate_precommit_fee_bytes(core,stimulus_bytes)
    prepared=prepare_policy_genesis(core_bytes=core_bytes,expected_core_sha256=core_sha,
        expected_source_lock_sha256=x.source_lock_sha,source_lock_bytes=lock,
        source_artifacts=artifacts,expected_source_artifacts=expected,stimulus_bytes=stimulus_bytes,
        manifest_bytes=manifest,expected_manifest_sha256=sha(manifest),
        edition_bytes=edition,expected_edition_sha256=sha(edition))
    transport,contract,admission_bytes,risk=derive_bound_admission_records(prepared)
    prepare_bound_admission(prepared,expected_transport_identity_bytes=transport,expected_transport_commitment=sha(transport),
        expected_public_contract_core_bytes=contract,expected_public_contract_core_sha256=sha(contract),
        expected_admission_envelope_bytes=admission_bytes,expected_admission_commitment=sha(admission_bytes),
        expected_risk_execution_sha256=risk)
    files={"private-core.json":core_bytes,"stimulus.json":stimulus_bytes,"fee-manifest.json":manifest,
           "fee-edition.json":edition,"transport-identity.json":transport,
           "public-contract-core.json":contract,"admission-envelope.json":admission_bytes}
    x.private_output.mkdir()
    for name,raw in files.items():(x.private_output/name).write_bytes(raw)
    safe={"schema":"marketworld-bound-native-known-engineering-private-commitments-v1",
          "scope":"no market/DB/launch, root must separately approve exact commitments",
          "source_lock_sha256":x.source_lock_sha,"source_artifacts":asdict(expected),
          "verified_runtime":asdict(admission),"file_sha256":{name:sha(raw) for name,raw in files.items()},
          "risk_execution_sha256":risk,"nominal_baseline_ledger_sha256":baseline}
    x.safe_output.write_bytes(json.dumps(safe,sort_keys=True,separators=(",",":"),allow_nan=False).encode())
    print(json.dumps(safe,sort_keys=True))

if __name__=="__main__":main()
