"""Stage12 developer preview launcher (external; does not modify qualified host).

Run with exact Windows CPython3.12.10 x64 -I -B. Doctor is no-market.
Start opens one trusted local unranked engineering preview, not B1 replay.
"""
from __future__ import annotations
import argparse,csv,hashlib,json,os,platform,stat,subprocess,sys,uuid,zipfile
from pathlib import Path
from urllib.parse import urlsplit

BUNDLE_SHA="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
MANIFEST="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
SOURCE_LOCK="2f043d87fb23cd1c96840be30f6b6e3811b4d92b29b88d9b570e89266d949eaa"
B0="c698f5a0c165ce319f0b0618aa93ed41554954d322a8d2809c780e7fa2f478be"
STIMULUS="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
ARTIFACT_HELPER="967d14a73406e5cf41f051332ed7a18f64fae13672e18f14c3cb32a01376dea2"
DERIVER="72a4f082059989a3ad5fb484fb7e29e8b24ab8efcda22e3929358c5b65d2fa97"
ENV_KEYS=("MW_PRODUCT_URL","MW_PRODUCT_ENTRANT_TOKEN","MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT",
          "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT","MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256")
def need(ok:object,label:str)->None:
    if not ok:raise RuntimeError(label)
def digest(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def file_sha(path:Path)->str:
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def canon(value:object)->bytes:return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def check_file(path:Path,sha:str)->None:
    no_reparse(path);need(path.is_file() and file_sha(path)==sha,"exact input differs: "+path.name)
def no_reparse(path:Path)->None:
    for p in [path,*path.parents]:
        if p.exists() or p.is_symlink():
            st=p.lstat()
            need(not stat.S_ISLNK(st.st_mode) and not (getattr(st,"st_file_attributes",0)&0x400),"reparse/symlink path refused")
def runtime()->None:
    need(sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64")
         and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,
         "exact isolated Windows CPython3.12.10 x64 required")
def atom(path:Path,body:object)->None:
    tmp=path.with_name(path.name+".tmp")
    with tmp.open("xb") as f:f.write(canon(body))
    os.replace(tmp,path)
def own_session()->Path:
    # Fresh path inside current account's LocalAppData only. Not a sandbox
    # against the same Windows identity, administrator or hostile host.
    parent=Path(os.environ["LOCALAPPDATA"]).absolute()
    no_reparse(parent);need(parent.is_dir(),"missing local user data directory")
    root=parent/("MarketWorld-bound-preview-"+uuid.uuid4().hex)
    root.mkdir();no_reparse(root)
    sid_row=next(csv.reader([subprocess.check_output(["whoami.exe","/user","/fo","csv","/nh"],text=True,errors="replace").strip()]))
    need(len(sid_row)==2 and sid_row[1].startswith("S-1-"),"cannot identify current Windows principal")
    sid=sid_row[1]
    # Remove inherited entries and apply current account plus LocalSystem only.
    subprocess.run(["icacls.exe",str(root),"/inheritance:r","/grant:r",f"*{sid}:(OI)(CI)F","*S-1-5-18:(OI)(CI)F"],
                   stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT,check=True)
    subprocess.run(["icacls.exe",str(root),"/setowner",f"*{sid}"],stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT,check=True)
    ps="$a=Get-Acl -LiteralPath $env:MW_ACL_CHECK_PATH; $r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])|ForEach-Object{ @{sid=$_.IdentityReference.Value;allow=($_.AccessControlType -eq 'Allow');inherited=$_.IsInherited} }); @{protected=$a.AreAccessRulesProtected;owner=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;rules=$r}|ConvertTo-Json -Compress -Depth 4"
    env=dict(os.environ,MW_ACL_CHECK_PATH=str(root))
    check=json.loads(subprocess.check_output(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps],env=env,text=True))
    need(check["protected"] and check["owner"]==sid
         and {r["sid"] for r in check["rules"]}=={sid,"S-1-5-18"}
         and all(r["allow"] and not r["inherited"] for r in check["rules"]),"owner-only session ACL not verified")
    return root
def checked_run(argv:list[str],log:Path)->None:
    # Only the protected local owner diagnostic file receives helper output;
    # this runs before any listener/bearer exists. No arbitrary console logs.
    r=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    with log.open("ab") as f:
        f.write(("helper exit "+str(r.returncode)+"\\n").encode());f.write(r.stdout[-65536:]);f.write(r.stderr[-65536:]);f.write(b"\\n")
    need(r.returncode==0,"external offline preparation failed (exit "+str(r.returncode)+")")
def prepare(x:argparse.Namespace,root:Path)->tuple[dict,dict]:
    for path,sha in ((x.bundle_zip,BUNDLE_SHA),(x.bundle/"freeze-manifest.json",MANIFEST),
                     (x.bundle/"runtime-source-lock.json",SOURCE_LOCK),(x.approved_b0,B0),
                     (x.artifact_helper,ARTIFACT_HELPER),(x.deriver,DERIVER)):
        check_file(path,sha)
    py=[sys.executable,"-I","-B"]
    log=root/"private-preparation.log"
    checked_run([*py,str(x.artifact_helper),"verify",str(x.bundle),MANIFEST],log)
    checked_run([*py,str(x.artifact_helper),"preimport",str(x.bundle),str(x.package_root),str(root/"safe-preimport.json")],log)
    with zipfile.ZipFile(x.bundle/"source.zip") as z:
        stimulus=z.read("src/marketworld/scenarios/fixtures/exam_stimulus_known_demo.json")
    need(digest(stimulus)==STIMULUS,"exact public fixture differs")
    (root/"known-public-fixture.json").write_bytes(stimulus)
    checked_run([*py,str(x.deriver),str(x.bundle),str(root/"private-inputs"),str(root/"safe-private-commitments.json"),
                 "--source-lock-sha",SOURCE_LOCK,"--stimulus",str(root/"known-public-fixture.json"),
                 "--stimulus-sha",STIMULUS,"--seed","314159265"],log)
    need(file_sha(root/"safe-private-commitments.json")==B0,"exact known engineering B0 differs")
    approved=json.loads(x.approved_b0.read_bytes())
    need(approved==json.loads((root/"safe-private-commitments.json").read_bytes()),"private commitment differs")
    # Native imports are additional installation assurance; no exchange/DB.
    import fastapi,uvicorn,pydantic_core,httptools,yaml,watchfiles,websockets,zstandard
    from importlib import import_module
    for name in ("httptools.parser.parser","httptools.parser.url_parser","pydantic_core._pydantic_core",
                 "yaml._yaml","watchfiles._rust_notify","websockets.speedups","zstandard.backend_c"):
        import_module(name)
    files={n:(root/"private-inputs"/n).read_bytes() for n in approved["file_sha256"]}
    need(all(digest(b)==approved["file_sha256"][n] for n,b in files.items()),"private input bytes differ")
    return approved,files
def start(x:argparse.Namespace,root:Path,approved:dict,files:dict)->None:
    from marketworld.scenarios.bound_operator_runtime import FrozenOperatorInputs,run_bound_operator
    from marketworld.scenarios.runtime_source_lock_v1 import RuntimeArtifactsV1,ExpectedRuntimeArtifactsV1
    h=approved["file_sha256"];host=list((x.bundle/"host").glob("*.whl"));need(len(host)==1,"host wheel count")
    inputs=FrozenOperatorInputs(core_bytes=files["private-core.json"],core_sha256=h["private-core.json"],
        source_lock_bytes=(x.bundle/"runtime-source-lock.json").read_bytes(),source_lock_sha256=SOURCE_LOCK,
        source_artifacts=RuntimeArtifactsV1(x.bundle/"source.zip",host[0],x.bundle/"wheelhouse",x.bundle/"runtime-win-cp312-hashes.txt"),
        expected_source_artifacts=ExpectedRuntimeArtifactsV1(**approved["source_artifacts"]),
        stimulus_bytes=files["stimulus.json"],manifest_bytes=files["fee-manifest.json"],manifest_sha256=h["fee-manifest.json"],
        edition_bytes=files["fee-edition.json"],edition_sha256=h["fee-edition.json"],
        transport_identity_bytes=files["transport-identity.json"],transport_commitment=h["transport-identity.json"],
        public_contract_core_bytes=files["public-contract-core.json"],public_contract_core_sha256=h["public-contract-core.json"],
        admission_envelope_bytes=files["admission-envelope.json"],admission_commitment=h["admission-envelope.json"],
        risk_execution_sha256=approved["risk_execution_sha256"])
    handoff=root/"session.json";announced=False
    def notify(message:dict)->None:
        nonlocal announced
        need(not announced and message["ranking_eligible"] is False,"unexpected duplicate/qualified announcement")
        need(message["plan_commitment"]==inputs.core_sha256 and message["transport_commitment"]==inputs.transport_commitment
             and message["admission_commitment"]==inputs.admission_commitment
             and message["public_contract_core_sha256"]==inputs.public_contract_core_sha256,"actual announcement identity differs")
        url=urlsplit(message["url"])
        need(url.scheme=="http" and url.hostname=="127.0.0.1" and url.port is not None
             and not url.path and not url.query and not url.fragment and not url.username and not url.password,"nonloopback listener refused")
        need(isinstance(message["entrant_token"],str) and bool(message["entrant_token"]),"missing scoped credential")
        values=dict(zip(ENV_KEYS,(message["url"],message["entrant_token"],inputs.transport_commitment,
                                  inputs.admission_commitment,inputs.public_contract_core_sha256),strict=True))
        atom(handoff,{"schema":"marketworld-bound-preview-local-session-v1","mode":"trusted-local-unranked-preview",
                      "environment":values,"actual_protocol_decision_seconds":2,"terminal_ack_seconds":5,
                      "ready_wait_after_history_seconds":180,"ranking_eligible":False})
        announced=True
        # No bearer or credential value on console; only protected file path.
        print("SESSION FILE (current Windows owner only):",handoff,flush=True)
        print("Connect the trusted external agent now; wait for history before readiness.",flush=True)
    try:
        run_bound_operator(root/"operator",inputs,trusted_announce=notify)
        atom(root/"preview-status.json",{"status":"operator-complete","ranking_eligible":False,"score_eligible":False,
             "external_independent_b1_verifier_claimed":False,"scope":"local trusted preview, not formal B1 evidence"})
    except BaseException as exc:
        atom(root/"preview-status.json",{"status":"failed","exception_type":type(exc).__name__,
             "ranking_eligible":False,"score_eligible":False,"external_independent_b1_verifier_claimed":False})
        raise
    finally:
        # Handoff expires when listener closes; remove bearer on normal or
        # caught failure. Hard kill may leave stale file, never reusable token.
        if handoff.exists():handoff.unlink()
        tmp=handoff.with_name(handoff.name+".tmp")
        if tmp.exists():tmp.unlink()
def main()->int:
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["doctor","start"])
    for n in ("bundle-zip","bundle","package-root","approved-b0","artifact-helper","deriver"):p.add_argument("--"+n,type=Path,required=True)
    x=p.parse_args();runtime()
    for k in ("bundle_zip","bundle","package_root","approved_b0","artifact_helper","deriver"):
        setattr(x,k,getattr(x,k).absolute());no_reparse(getattr(x,k))
    root=own_session()
    print("Protected local preview directory:",root,flush=True)
    try:
        approved,files=prepare(x,root)
        print("Exact source, offline dependencies, native imports and engineering commitments verified.",flush=True)
        if x.mode=="doctor":
            atom(root/"preview-status.json",{"status":"doctor-no-market","market_started":False,"database_created":False,
                 "ranking_eligible":False,"safe_b0_sha256":B0})
        else:start(x,root,approved,files)
        print("Local preview status:",root/"preview-status.json",flush=True)
        return 0
    except BaseException as exc:
        if not (root/"preview-status.json").exists():atom(root/"preview-status.json",{"status":"failed","exception_type":type(exc).__name__,"ranking_eligible":False})
        print("Local preview failed:",type(exc).__name__,"(see protected preview directory)",flush=True)
        return 1
if __name__=="__main__":raise SystemExit(main())
