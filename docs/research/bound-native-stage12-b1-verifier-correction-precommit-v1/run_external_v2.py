"""Neutral external launcher template; one root-approved known engineering run.

Not a runnable admission from self-derived digests. Requires separately frozen
external precommit, retained artifact bundle verification and exact private
commitment regeneration. The operator runtime remains authoritative.
"""
from __future__ import annotations

import argparse,json,os,subprocess,sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from marketworld.scenarios.bound_operator_runtime import FrozenOperatorInputs, run_bound_operator
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1

ENV=("MW_PRODUCT_URL","MW_PRODUCT_ENTRANT_TOKEN","MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT","MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT","MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256")

def digest(raw:bytes)->str:return sha256(raw).hexdigest()
def require(ok:object,detail:str)->None:
    if not ok:raise ValueError(detail)
def write(path:Path,value:object)->None:
    path.write_bytes(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode())

def main()->None:
    p=argparse.ArgumentParser()
    for name in ("bundle","private","private_commitments","external_precommit","sdk","verifier","verifier_precommit","participant_python","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--expected-precommit-sha",required=True)
    x=p.parse_args()
    raw=x.external_precommit.read_bytes();require(digest(raw)==x.expected_precommit_sha,"external approved precommit differs")
    pre=json.loads(raw)
    require(pre["schema"]=="marketworld-bound-integrated-one-known-engineering-precommit-v1"
            and pre["argv"]==["{PYTHON_EXECUTABLE}","-I","-B","{SDK_ARTIFACT}"]
            and pre["entrant_env"]==list(ENV) and pre["ranking_eligible"] is False
            and pre["participant_runtime_profile"]=="stdlib-only-cpython3.12.10-x64-isolated-no-bytecode",
            "unsupported external approval")
    require(digest(Path(__file__).read_bytes())==pre["launcher_sha256"],"external launcher bytes differ")
    require(pre["scope"]=="one-known-engineering-accelerated-720-market-180-decisions-no-blind-no-rank"
            and pre["resource_budgets"]=={"host_wall_seconds":1200,"decision_seconds":2,"terminal_ack_seconds":5,"participant_preterminal_wait_seconds":1200,"rss_bytes":1073741824,"workspace_bytes":1073741824},
            "external scope/budget differs")
    require(digest((x.bundle/"freeze-manifest.json").read_bytes())==pre["artifact_manifest_sha256"],"bundle commitment differs")
    private_raw=x.private_commitments.read_bytes()
    require(digest(private_raw)==pre["private_commitments_sha256"],"regenerated private commitment file differs")
    commitments=json.loads(private_raw)
    require(commitments["file_sha256"]==pre["private_file_sha256"]
            and commitments["risk_execution_sha256"]==pre["risk_execution_sha256"],
            "private input commitment differs")
    expected=ExpectedRuntimeArtifactsV1(**json.loads((x.bundle/"expected-artifacts.json").read_bytes()))
    require(asdict(expected)==commitments["source_artifacts"]==pre["source_artifacts"]
            and commitments["source_lock_sha256"]==pre["source_lock_sha256"],"source expectation differs")
    host=list((x.bundle/"host").glob("*.whl"));require(len(host)==1,"host wheel count")
    source_lock=(x.bundle/"runtime-source-lock.json").read_bytes()
    require(digest(source_lock)==pre["source_lock_sha256"],"source lock bytes differ")
    artifacts=RuntimeArtifactsV1(x.bundle/"source.zip",host[0],x.bundle/"wheelhouse",x.bundle/"runtime-win-cp312-hashes.txt")
    names=("private-core.json","stimulus.json","fee-manifest.json","fee-edition.json","transport-identity.json","public-contract-core.json","admission-envelope.json")
    require(set(commitments["file_sha256"])==set(names),"private input set differs")
    files={name:(x.private/name).read_bytes() for name in names}
    for name,data in files.items():require(digest(data)==pre["private_file_sha256"][name],"private input bytes differ")
    probe=subprocess.run([str(x.participant_python.resolve()),"-I","-B","-c",
        "import sys,platform,importlib.util;assert sys.version_info[:3]==(3,12,10) and platform.system()=='Windows' and platform.machine().lower() in ('amd64','x86_64') and importlib.util.find_spec('marketworld') is None"],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    require(probe.returncode==0,"participant interpreter is not expected isolated stdlib-only runtime")
    sdk_bytes=x.sdk.read_bytes()
    require(digest(sdk_bytes)==pre["sdk_sha256"],"reference SDK bytes differ")
    require(digest(x.verifier.read_bytes())==pre["external_verifier_sha256"],"externally frozen independent verifier bytes differ")
    vpraw=x.verifier_precommit.read_bytes()
    require(digest(vpraw)==pre["external_verifier_precommit_sha256"],"external verifier precommit differs")
    vp=json.loads(vpraw)
    expected_vp={
        "version":"marketworld-bound-external-verifier-input-v1",
        "core_sha256":pre["private_file_sha256"]["private-core.json"],
        "source_lock_sha256":pre["source_lock_sha256"],
        "stimulus_sha256":pre["private_file_sha256"]["stimulus.json"],
        "manifest_sha256":pre["private_file_sha256"]["fee-manifest.json"],
        "edition_sha256":pre["private_file_sha256"]["fee-edition.json"],
        "transport_commitment":pre["private_file_sha256"]["transport-identity.json"],
        "public_contract_core_sha256":pre["private_file_sha256"]["public-contract-core.json"],
        "admission_commitment":pre["private_file_sha256"]["admission-envelope.json"],
        "risk_execution_sha256":pre["risk_execution_sha256"],
        "sdk_sha256":pre["sdk_sha256"],"verifier_sha256":pre["external_verifier_sha256"],
        "source_artifacts":pre["source_artifacts"],
    }
    require(vp==expected_vp,"independent verifier precommit does not bind same exact launch")
    inputs=FrozenOperatorInputs(
        core_bytes=files["private-core.json"],core_sha256=pre["private_file_sha256"]["private-core.json"],
        source_lock_bytes=source_lock,source_lock_sha256=pre["source_lock_sha256"],
        source_artifacts=artifacts,expected_source_artifacts=expected,stimulus_bytes=files["stimulus.json"],
        manifest_bytes=files["fee-manifest.json"],manifest_sha256=pre["private_file_sha256"]["fee-manifest.json"],
        edition_bytes=files["fee-edition.json"],edition_sha256=pre["private_file_sha256"]["fee-edition.json"],
        transport_identity_bytes=files["transport-identity.json"],transport_commitment=pre["private_file_sha256"]["transport-identity.json"],
        public_contract_core_bytes=files["public-contract-core.json"],public_contract_core_sha256=pre["private_file_sha256"]["public-contract-core.json"],
        admission_envelope_bytes=files["admission-envelope.json"],admission_commitment=pre["private_file_sha256"]["admission-envelope.json"],
        risk_execution_sha256=pre["risk_execution_sha256"])
    root=x.output;root.mkdir()
    entrant=root/"entrant";entrant.mkdir()
    sdk=entrant/"bound_admission_sdk.py";sdk.write_bytes(sdk_bytes)
    child=None;phase="before-operator";host_returned=False;safe={"status":"failed","precommit_sha256":x.expected_precommit_sha,"ranking_eligible":False}
    trace=root/"private-sdk-trace.jsonl";stderr=root/"private-sdk-stderr.txt"
    try:
        with trace.open("xb") as stdout,stderr.open("xb") as err:
            def notify(message:dict)->None:
                nonlocal child,phase
                require(child is None,"duplicate trusted announcement")
                require(message["ranking_eligible"] is False and message["plan_commitment"]==inputs.core_sha256
                        and message["transport_commitment"]==inputs.transport_commitment
                        and message["admission_commitment"]==inputs.admission_commitment
                        and message["public_contract_core_sha256"]==inputs.public_contract_core_sha256,"actual announcement identity differs")
                url=urlsplit(message["url"])
                require(url.scheme=="http" and url.hostname=="127.0.0.1" and url.port is not None and not url.path and not url.query and not url.fragment and not url.username and not url.password,"unexpected participant listener")
                env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP") if k in os.environ}
                env.update(MW_PRODUCT_URL=message["url"],MW_PRODUCT_ENTRANT_TOKEN=message["entrant_token"],
                           MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT=inputs.transport_commitment,
                           MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT=inputs.admission_commitment,
                           MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256=inputs.public_contract_core_sha256)
                child=subprocess.Popen([str(x.participant_python.resolve()),"-I","-B",str(sdk.resolve())],cwd=entrant,env=env,stdout=stdout,stderr=err)
                phase="entrant-started"
            result=run_bound_operator(root/"market",inputs,trusted_announce=notify)
            host_returned=True;phase="operator-returned"
            require(child is not None,"no external participant process")
            code=child.wait(timeout=30)
            require(code==0,"external participant did not complete")
            safe.update(status="host-client-complete-independent-verifier-pending",sdk_exit_code=code,host_exit_code=0,
                        operator_result_sha256=digest((root/"market"/"public-result.json").read_bytes()))
        safe["sdk_trace_sha256"]=digest(trace.read_bytes())
        write(root/"safe-status.json",safe)
    except BaseException as exc:
        safe.update(status="failed",phase=phase,exception_type=type(exc).__name__,host_function_returned=host_returned)
        if child is not None:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:child.kill();child.wait()
            safe["sdk_exit_code"]=child.returncode
        # Do not turn an accepted ACK or sealed market into an external-client pass.
        if trace.exists():safe["sdk_trace_sha256"]=digest(trace.read_bytes())
        if stderr.exists():safe["sdk_stderr_sha256"]=digest(stderr.read_bytes())
        failure=root/"market"/"private-operator-failure.json"
        if failure.exists():
            record=json.loads(failure.read_bytes())
            safe["operator_failure"]={k:record[k] for k in ("phase","exception_type","admission_commitment","recovery_verified","terminal_ack","ranking_eligible","score_eligible") if k in record}
        write(root/"safe-status.json",safe)
        raise SystemExit(1) from None
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.kill();child.wait()

if __name__=="__main__":main()
