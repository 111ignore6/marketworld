"""Trusted prelaunch verification of frozen B1 external inputs; no market, DB, SDK execution, or claimed process-exit proof."""
from __future__ import annotations
import argparse,ast,hashlib,json,runpy,subprocess,sys,tempfile
from pathlib import Path
from types import SimpleNamespace

def sha(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def canonical(value:object)->bytes:return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def require(ok:object,label:str)->None:
    if not ok:raise ValueError(label)
def main()->None:
    parser=argparse.ArgumentParser()
    for n in ("bundle","private","private_commitments","external_precommit","sdk","verifier","verifier_precommit","launcher","output"):
        parser.add_argument(n,type=Path)
    parser.add_argument("--expected-precommit-sha",required=True)
    x=parser.parse_args()
    raw=x.external_precommit.read_bytes();pre=json.loads(raw)
    require(raw==canonical(pre) and sha(raw)==x.expected_precommit_sha,"external precommit differs")
    require(sha(Path(__file__).read_bytes())==pre["preflight_sha256"],"preflight source differs")
    for path,key in ((x.sdk,"sdk_sha256"),(x.verifier,"external_verifier_sha256"),(x.verifier_precommit,"external_verifier_precommit_sha256"),(x.launcher,"launcher_sha256"),(x.private_commitments,"private_commitments_sha256")):
        require(sha(path.read_bytes())==pre[key],"external bytes differ: "+key)
    for p in (x.sdk,x.verifier,x.launcher):ast.parse(p.read_bytes())
    sdk_raw=x.sdk.read_bytes();i=sdk_raw.index(b"def action_id():");j=sdk_raw.index(b"\ndef main():",i)
    require(j-i==4821 and sha(sdk_raw[i:j])==pre["reference_policy_sha256"],"reference policy source differs")
    host=list((x.bundle/"host").glob("*.whl"));require(len(host)==1,"host wheel count")
    vp=json.loads(x.verifier_precommit.read_bytes())
    require(vp["source_artifacts"]==pre["source_artifacts"],"verifier artifact identity differs")
    flags=("--operator-root","--client-trace","--sdk-file","--precommit","--source-zip","--host-wheel","--wheelhouse","--runtime-hash-lock","--output","--expected-precommit-sha256","--client-exit-code","--host-exit-code")
    help_result=subprocess.run([sys.executable,"-I","-B",str(x.verifier),"--help"],capture_output=True,text=True,timeout=15)
    require(help_result.returncode==0 and all(f in help_result.stdout for f in flags),"verifier CLI incompatible")
    aliases={"private-policy-core.json":"private-core.json","private-source-lock.json":None,
             "private-stimulus.json":"stimulus.json","private-market-manifest.json":"fee-manifest.json",
             "private-fee-edition.json":"fee-edition.json","private-transport-identity.json":"transport-identity.json",
             "private-public-contract-core.json":"public-contract-core.json","private-admission-envelope.json":"admission-envelope.json"}
    namespace=runpy.run_path(str(x.verifier),run_name="_external_preflight_only")
    require(set(namespace["FILE_COMMITS"])==set(aliases),"verifier frozen-input keyset differs")
    with tempfile.TemporaryDirectory(dir=x.private.parent) as temp:
        tmp=Path(temp)
        for alias,local in aliases.items():
            source=(x.private/local) if local else (x.bundle/"runtime-source-lock.json")
            (tmp/alias).write_bytes(source.read_bytes())
        # The independent precommit parser requires numeric exits. Zero here is
        # an explicit schema-only fixture, not actual process evidence. B1 will
        # pass real captured exit codes to the separate full verifier invocation.
        args=SimpleNamespace(precommit=x.verifier_precommit,expected_precommit_sha256=pre["external_verifier_precommit_sha256"],
            client_exit_code=0,host_exit_code=0,sdk_file=x.sdk,source_zip=x.bundle/"source.zip",host_wheel=host[0],
            runtime_hash_lock=x.bundle/"runtime-win-cp312-hashes.txt",operator_root=tmp)
        actual,frozen=namespace["precommit"](args)
        require(actual==vp and len(frozen)==8,"verifier exact precommit mismatch")
    with x.output.open("xb") as f:f.write(canonical({"status":"independent-verifier-cli-and-input-preflight-only","external_precommit_sha256":x.expected_precommit_sha,
        "external_verifier_precommit_sha256":pre["external_verifier_precommit_sha256"],"external_verifier_sha256":pre["external_verifier_sha256"],
        "launcher_sha256":pre["launcher_sha256"],"sdk_sha256":pre["sdk_sha256"],"verified_frozen_private_inputs":8,
        "actual_process_exit_proof":False,"market_started":False,"database_created":False}))
if __name__=="__main__":main()
