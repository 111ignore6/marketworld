"""External portable preview usability orchestrator. Executes exact public CMD entry points.
Never reads the bearer/session JSON. Actual process exits and private trace are preserved
locally for a separately committed external verifier; only safe metadata is public.
"""
from __future__ import annotations
import argparse,hashlib,json,os,platform,subprocess,sys,time
from pathlib import Path

def need(ok:object,label:str)->None:
    if not ok:raise RuntimeError(label)
def sha(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def file_sha(p:Path)->str:
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def canon(obj:object)->bytes:return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def write(p:Path,obj:object)->None:
    tmp=p.with_suffix(".tmp");tmp.write_bytes(canon(obj));os.replace(tmp,p)
def read(p:Path)->dict:return json.loads(p.read_bytes())
def check_runtime()->None:
    need(sys.platform=="win32" and sys.version_info[:3]==(3,12,10) and sys.flags.isolated
         and sys.dont_write_bytecode and platform.machine().lower() in ("amd64","x86_64"),"native isolated interpreter differs")
def cmdline(script:Path,args:tuple[str,...]=())->str:
    # cmd /d /s /c ""C:\path spaces\script.cmd" "arg spaces""
    # Only fixed disposable local paths and session-file path, never bearer.
    command=str(Path(os.environ["SystemRoot"])/"System32"/"cmd.exe")
    values=(str(script.absolute()),*args)
    need(all(v and not any(c in v for c in '"%&|<>^!\r\n') for v in values),"unsafe local CMD path")
    return f'"{command}" /d /s /c "'+" ".join('"'+v+'"' for v in values)+'"'
def env_for(owner_data:Path)->dict[str,str]:
    env={k:v for k,v in os.environ.items() if k.upper() not in ("GH_TOKEN","GITHUB_TOKEN","PYTHONPATH","PYTHONHOME")
         and not k.upper().startswith("ACTIONS_RUNTIME_")}
    env["LOCALAPPDATA"]=str(owner_data)
    return env
def run_cmd(script:Path,args:tuple[str,...],cwd:Path,env:dict,stdout,stderr):
    exe=str(Path(os.environ["SystemRoot"])/"System32"/"cmd.exe")
    return subprocess.Popen(cmdline(script,args),executable=exe,cwd=cwd,env=env,stdout=stdout,stderr=stderr)
def load_precommit(x:argparse.Namespace)->dict:
    raw=x.precommit.read_bytes();need(sha(raw)==x.expected_precommit_sha,"exact external preview precommit differs")
    p=json.loads(raw);need(raw==canon(p),"noncanonical precommit")
    need(p["schema"]=="marketworld-bound-portable-preview-one-actual-v1"
         and p["scope"]=="same-known-engineering-profile-portable-user-entry-verified-no-rank"
         and p["ranking_eligible"] is False and p["launcher_sha256"]==file_sha(Path(__file__)),
         "external preview identity differs")
    need(p["command_argv"]=={"host":["StartPreview.cmd"],"reference":["RunReference.cmd","{PROTECTED_SESSION_PATH}"]}
         and p["driver_handoff_wait_seconds"]==90 and p["driver_total_wait_seconds"]==1320,
         "external driver contract differs")
    return p
def check_package(x:argparse.Namespace,p:dict)->None:
    manifest=x.package/"package-manifest.json"
    need(file_sha(manifest)==p["package_manifest_sha256"],"package manifest differs")
    obj=read(manifest);files=obj["files"];need(len(files)==1049,"package count differs")
    actual={}
    for f in x.package.rglob("*"):
        if f.is_symlink() or (getattr(f.lstat(),"st_file_attributes",0)&0x400):raise RuntimeError("package reparse path")
        if f.is_dir() or f==manifest:continue
        need(f.is_file(),"package nonregular path");n=f.relative_to(x.package).as_posix()
        actual[n]={"bytes":f.stat().st_size,"sha256":file_sha(f)}
    need(actual==files,"exact actual package file map differs")
    for n,digest in p["critical_package_assets"].items():need(file_sha(x.package/n)==digest,"critical entry asset differs")
def cmd_probe(x:argparse.Namespace,p:dict)->None:
    root=x.safe_root;root.mkdir()
    # No host or SDK: two disposable CMD fixtures validate Windows quoting
    # for actual user-facing entry syntax and argument with spaces.
    folder=root/"CMD path with spaces";folder.mkdir()
    noarg=folder/"no arg.cmd";noarg.write_bytes(b"@echo off\r\nif not \"%~1\"==\"\" exit /b 38\r\nexit /b 37\r\n")
    onearg=folder/"one arg.cmd";onearg.write_bytes(b"@echo off\r\nif not \"%~1\"==\"fixture path with spaces\" exit /b 40\r\nexit /b 39\r\n")
    env=env_for(root)
    with open(os.devnull,"wb") as sink:
        r=run_cmd(noarg,(),folder,env,sink,sink);need(r.wait(timeout=10)==37,"actual noarg CMD quoting failed")
        r=run_cmd(onearg,("fixture path with spaces",),folder,env,sink,sink);need(r.wait(timeout=10)==39,"actual onearg CMD quoting failed")
    write(root/"safe-cmd-quote-preflight.json",{"status":"native-cmd-quoting-preflight-only","external_precommit_sha256":x.expected_precommit_sha,
        "noarg_expected_exit":37,"onearg_expected_exit":39,"market_started":False,"credential_created":False})
def stop_tree(proc:subprocess.Popen|None)->bool:
    if proc is None or proc.poll() is not None:return False
    tool=Path(os.environ["SystemRoot"])/"System32"/"taskkill.exe"
    subprocess.run([str(tool),"/PID",str(proc.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
    try:proc.wait(timeout=10)
    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    return True
def one_actual(x:argparse.Namespace,p:dict)->None:
    check_package(x,p)
    need(x.cli_preflight is not None and x.cmd_preflight is not None,"preflight proofs required")
    cli=read(x.cli_preflight);cmd=read(x.cmd_preflight)
    need(cli["status"]=="independent-verifier-cli-and-input-preflight-only"
         and cli["external_precommit_sha256"]==x.expected_precommit_sha
         and cli["external_verifier_precommit_sha256"]==p["external_verifier_precommit_sha256"]
         and cli["external_verifier_sha256"]==p["external_verifier_sha256"]
         and cli["verified_frozen_private_inputs"]==8 and cli["market_started"] is False
         and cmd["status"]=="native-cmd-quoting-preflight-only"
         and cmd["external_precommit_sha256"]==x.expected_precommit_sha,"preflight identity differs")
    root=x.safe_root;root.mkdir();x.owner_data.mkdir()
    host=reference=None;session=None
    env=env_for(x.owner_data)
    status={"status":"failed","external_precommit_sha256":x.expected_precommit_sha,"ranking_eligible":False,"credential_read_by_orchestrator":False}
    begin=time.monotonic();phase="before-host"
    host_cmd=x.package/"StartPreview.cmd";reference_cmd=x.package/"RunReference.cmd"
    try:
        # Raw logs stay in disposable private local directory, never uploaded.
        with (root/"private-host.stdout").open("xb") as ho,(root/"private-host.stderr").open("xb") as he, (root/"private-reference.stdout").open("xb") as ro,(root/"private-reference.stderr").open("xb") as re:
            host=run_cmd(host_cmd,(),x.package,env,ho,he);phase="host-started"
            while time.monotonic()-begin<90:
                need(host.poll() is None,"host exited before handoff")
                children=list(x.owner_data.glob("MarketWorld-bound-preview-*"))
                need(len(children)<=1,"duplicate owner session")
                if children:
                    session=children[0]
                    need(session.is_dir() and not session.is_symlink(),"invalid owner session path")
                    handoff=session/"session.json"
                    # Human-facing publication occurs only AFTER actual file ACL
                    # re-read. Do not race the file creation before that check.
                    marker=("SESSION FILE (current Windows owner only): "+str(handoff)).encode("utf-8")
                    try:announced=marker in (root/"private-host.stdout").read_bytes().splitlines()
                    except OSError as exc:
                        if getattr(exc,"winerror",None) not in (5,32,33):raise
                        announced=False
                    if handoff.is_file() and announced:break
                time.sleep(.05)
            else:raise RuntimeError("protected session handoff not observed")
            need(session is not None and handoff.is_file(),"handoff absent")
            # Only path, never credential bytes. Reference user entry consumes
            # file inside its own stdlib-only runtime as documented.
            reference=run_cmd(reference_cmd,(str(handoff),),x.package,env,ro,re);phase="reference-started";status["handoff_path_observed"]=True;status["handoff_path_announced_after_acl"]=True
            while time.monotonic()-begin<1320:
                hc=host.poll();rc=reference.poll()
                if hc is not None and hc!=0:raise RuntimeError("actual host failed")
                if rc is not None and rc!=0:raise RuntimeError("actual reference failed")
                if hc is not None and rc is not None:break
                time.sleep(.1)
            else:raise TimeoutError("external driver bound elapsed")
            hc=host.wait();rc=reference.wait();phase="both-returned"
            need(hc==rc==0,"actual CMD exits must be zero")
        # No secret file contents are accessed, even after completion.
        need(not handoff.exists(),"credential file not removed after host")
        status["handoff_removed"]=True
        sdk=read(session/"reference-sdk-exit.json");host_status=read(session/"preview-status.json")
        need(sdk["actual_exit_code"]==rc==0 and sdk["ranking_eligible"] is False
             and host_status["status"]=="operator-complete" and host_status["ranking_eligible"] is False
             and host_status["external_independent_b1_verifier_claimed"] is False,"CMD/SDK/host status mismatch")
        need(file_sha(session/"safe-private-commitments.json")==p["private_commitments_sha256"],"actual B0 differs")
        owner=read(session/"safe-owner-acl.json")
        need(owner["owner_current"] and owner["protected_dacl"] and owner["exact_current_and_system_rules"]==2
             and owner["synthetic_child_inherited_private_only"] and owner["synthetic_child_deleted"],"actual owner ACL proof differs")
        trace=session/"reference-sdk-trace.jsonl"
        need(trace.is_file() and trace.stat().st_size>0,"actual SDK trace missing")
        status.update(status="portable-host-client-complete-independent-verifier-pending",host_cmd_exit_code=hc,
            reference_cmd_exit_code=rc,sdk_exit_code=sdk["actual_exit_code"],sdk_trace_sha256=file_sha(trace),
            operator_result_sha256=file_sha(session/"operator"/"public-result.json"),
            actual_owner_acl_sha256=file_sha(session/"safe-owner-acl.json"),actual_b0_sha256=file_sha(session/"safe-private-commitments.json"))
        write(root/"safe-actual-process.json",status)
    except BaseException as exc:
        status.update(status="failed",phase=phase,exception_type=type(exc).__name__)
        status["host_tree_stopped"]=stop_tree(host);status["reference_tree_stopped"]=stop_tree(reference)
        if host is not None:status["host_cmd_exit_code"]=host.returncode
        if reference is not None:status["reference_cmd_exit_code"]=reference.returncode
        if session is not None and (session/"reference-sdk-exit.json").is_file():
            try:status["sdk_exit_code"]=read(session/"reference-sdk-exit.json").get("actual_exit_code")
            except (ValueError,OSError):status["sdk_exit_evidence_invalid"]=True
        if session is not None and (session/"reference-sdk-trace.jsonl").is_file():status["sdk_trace_sha256"]=file_sha(session/"reference-sdk-trace.jsonl")
        if session is not None:
            status["handoff_removed_after_cleanup"]=not (session/"session.json").exists()
            failure=session/"operator"/"private-operator-failure.json"
            if failure.exists():
                try:
                    f=read(failure);status["operator_failure"]={k:f[k] for k in ("phase","exception_type","recovery_verified","terminal_ack","ranking_eligible","score_eligible") if k in f}
                except (ValueError,OSError):status["operator_failure_evidence_invalid"]=True
        write(root/"safe-actual-process.json",status)
        raise SystemExit(1) from None
    finally:
        stop_tree(host);stop_tree(reference)
def main()->None:
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("probe","actual"))
    for n in ("package","owner-data","safe-root","precommit"):a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--expected-precommit-sha",required=True);a.add_argument("--cli-preflight",type=Path);a.add_argument("--cmd-preflight",type=Path)
    x=a.parse_args();check_runtime();p=load_precommit(x)
    if x.mode=="probe":cmd_probe(x,p)
    else:one_actual(x,p)
if __name__=="__main__":main()
