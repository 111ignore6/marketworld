"""Native Windows REST add-on intentional short actual lifecycle gate.

Uses exact previously accepted ZIP unchanged. One actual short paid session,
then protected stop. Separate no-market synthetic pre-spawn interruption test.
Uploads bounded safe proof only, never private rows/tokens/paths.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import platform
import secrets
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request
from zipfile import ZipFile

ZIP_SHA="b0ecb168d08edaf0d92ce68122079f96adb833841f92dd03e57ce93b6face01d"
ADDON_SHA="0d1b3b476a6a2df87ceef3a5f62cedf96476ace63f6354062f0215c2ece20cda"
BASE="/control/endogenous-sessions"
class Reject(RuntimeError):pass
def need(ok,label):
    if not ok:raise Reject(label)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def rows(path,n):
    with path.open("rb") as f:
        return [json.loads(f.readline()) for _ in range(n)]
def fresh_port():
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1",0));return s.getsockname()[1]

def run(archive,out,addon):
    need(os.name=="nt" and platform.machine().lower() in ("amd64","x86_64"),"native-windows-x64-required")
    need(sha(archive)==ZIP_SHA and archive.stat().st_size==54059940 and sha(addon)==ADDON_SHA,"package-or-addon-sha-differs")
    out.mkdir()
    proof=out/"safe-owner-control-short.json"
    state={"version":"marketworld-owner-control-native-short-v1","status":"incomplete",
           "scope":"one actual short paid REST startup/intentional stop; synthetic orphan before spawn; no full session/score",
           "ranking_eligible":False,"package_sha256":ZIP_SHA,"addon_sha256":ADDON_SHA}
    def publish(phase,**fields):
        state.update(phase=phase,**fields);proof.write_bytes(canonical(state))
    publish("extract")
    app=out/"真实 产品"
    app.mkdir()
    with ZipFile(archive) as z:
        need(z.testzip() is None and len(z.namelist())==len(set(n.casefold() for n in z.namelist())),"invalid-package-zip")
        for name in z.namelist():
            p=PurePosixPath(name)
            need(not p.is_absolute() and ".." not in p.parts and "\\" not in name and ":" not in name,"unsafe-package-member")
        z.extractall(app)
    runtime=app/"endogenous-runtime/python.exe"
    runner=app/"endogenous/operator_local_product.py"
    need(runtime.is_file() and sha(runner)=="ad6c63741221a63f1969d69a22205af47ea295b518abe5db75da42e89b67add4","actual-delivered-runner-differs")
    local=out/"用户 数据";local.mkdir()
    registry=out/"旧 控制"
    system=Path(os.environ["SystemRoot"])
    token=secrets.token_urlsafe(32)
    env=dict(os.environ)
    env.update({"PATH":str(system/"System32")+";"+str(system),"PYTHONHOME":str(out/"missing-home"),
                "PYTHONPATH":str(out/"missing-path"),"LOCALAPPDATA":str(local),
                "MW_OWNER_PRODUCT_NATIVE_ACCEPTANCE":"1","MARKETWORLD_CONTROL_TOKEN":token})
    for k in list(env):
        if k.startswith("MW_PRODUCT_") or k in ("VIRTUAL_ENV","GH_READ_TOKEN","MARKETWORLD_BLOCK_KERNEL","MARKETWORLD_LOCATOR_KERNEL"):
            env.pop(k)
    port=fresh_port()
    url=f"http://127.0.0.1:{port}"
    proc=None;run_id=None;activation=None;sequence=0
    def request(method,path,body=None,auth=True,expect=None,timeout=180):
        headers={"Authorization":"Bearer "+token} if auth else {}
        if body is not None:headers["Content-Type"]="application/json"
        req=urllib.request.Request(url+path,data=canonical(body) if body is not None else None,headers=headers,method=method)
        try:
            with urllib.request.urlopen(req,timeout=timeout) as response:
                code=response.status;raw=response.read(2<<20)
        except urllib.error.HTTPError as exc:
            code=exc.code;raw=exc.read(2<<20)
        obj=json.loads(raw)
        # Actual HTTP response body must never echo operator/entrant token,
        # session/manifest/package paths or raw market rows.
        if path.startswith(BASE):
            rendered=canonical(obj)
            need(token.encode() not in rendered and str(local).encode("unicode_escape") not in rendered
                 and "private-session.json" not in str(obj) and "entrant_token" not in str(obj)
                 and "manifest_path" not in str(obj) and "policy_manifest" not in str(obj),
                 "owner-http-private-information-leak")
            need(not any(k in str(obj) for k in ("private-core.json","private-sdk-trace.jsonl","full.sqlite3")),"owner-http-raw-file-leak")
        if expect is not None:need(code==expect,"unexpected-http-status-"+str(expect)+"-actual-"+str(code))
        return code,obj
    def launch_server():
        nonlocal proc,sequence
        sequence+=1
        with (out/f"private-control-{sequence}.stdout").open("xb") as stdout,(out/f"private-control-{sequence}.stderr").open("xb") as stderr:
            proc=subprocess.Popen([str(runtime),"-I","-B","-X","utf8",str(addon),
                "--package-root",str(app),"--control-root",str(registry),"--port",str(port)],
                cwd=out,env=env,stdout=stdout,stderr=stderr,stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        until=time.monotonic()+120
        while time.monotonic()<until and proc.poll() is None:
            try:
                if request("GET","/control/health",timeout=5)[0]==200:break
            except (OSError,ValueError):pass
            time.sleep(.5)
        else:raise Reject("addon-server-not-listening")
        # Independent native socket listener verification, no remote probe.
        net=subprocess.check_output([str(system/"System32/netstat.exe"),"-ano","-p","tcp"],env=env,
            text=True,errors="replace",timeout=20)
        lines=[line.split() for line in net.splitlines() if line.strip().startswith("TCP")]
        listeners=[row for row in lines if len(row)==5 and row[1].rsplit(":",1)[-1]==str(port)
            and row[3].upper()=="LISTENING"]
        need(listeners and all(row[1]==f"127.0.0.1:{port}" and row[4]==str(proc.pid) for row in listeners),
            "native-listener-not-exact-loopback")
    def stop_server():
        nonlocal proc
        if proc is None:return
        if proc.poll() is None:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
            try:proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                state["forced_harness_cleanup"]=True
                subprocess.run([str(system/"System32/taskkill.exe"),"/PID",str(proc.pid),"/T","/F"],
                    env=env,capture_output=True,timeout=30,check=False)
                proc.wait(timeout=30)
                raise Reject("addon-orderly-shutdown-timeout")
        proc=None
    def poll(sid,wanted,timeout=420):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            code,v=request("GET",BASE+"/"+sid,timeout=30)
            if code==200:
                if wanted(v):return v
                if v.get("state") in ("prepare-failed-retained","prepare-interrupted","failed-retained","interrupted-unverified"):
                    raise Reject("unexpected-owner-terminal-state-"+v["state"])
            elif code!=409:raise Reject("owner-status-unavailable")
            time.sleep(1)
        raise Reject("owner-status-timeout")
    def prepare(name,seed):
        _,v=request("POST",BASE,{"request_id":name,"seed":seed,"manifest_path":str(manifest)},expect=202)
        sid=v["session_id"]
        need(v["state"]=="preparing" and len(sid)==32,"unexpected-prepare-response")
        v=poll(sid,lambda x:x["state"]=="prepared",timeout=240)
        key={"precommit_sha256":v["precommit_sha256"],"activation_sha256":v["activation_sha256"]}
        root=local/("MarketWorld-owner-control-"+sid)
        need(sha(root/"private-precommit.json")==key["precommit_sha256"] and
             sha(root/"private-activation-seal.json")==key["activation_sha256"] and
             not (root/"operator").exists() and not (root/"private-attempt.json").exists(),"prepare-proof-or-no-market-differs")
        return sid,key,root
    try:
        launch_server()
        need(request("GET","/control/health",auth=False)[0]==401 and
            request("GET",BASE,auth=False)[0]==401,"operator-auth-missing")
        need(request("GET","/control/health",expect=200)[1]["scheduler"]=="manual","legacy-health-differs")
        need(request("GET","/control/runs",expect=200)[1]==[],"legacy-registry-not-empty")
        _,legacy=request("POST","/control/runs",{"request_id":"rest-legacy-fixture","config":{"kind":"manual-fixture"}},expect=201)
        need(legacy["state"]=="queued","legacy-registry-create-differs")
        need(request("POST","/control/runs/"+legacy["run_id"]+"/actions",{"action":"cancel"},expect=200)[1]["state"]=="cancelled",
            "legacy-registry-cancel-differs")
        request("POST",BASE,{"request_id":"bad-path","seed":1,"manifest_path":"..\\private.json"},expect=400)
        request("POST",BASE,{"request_id":"bad-unc","seed":1,"manifest_path":"\\\\invalid\\share\\x.json"},expect=400)
        invalid=request("POST",BASE,{"request_id":"invalid-shape","seed":1,"manifest_path":"private-secret-manifest","extra":"private-secret-value"},expect=422)[1]
        need(invalid=={"detail":"invalid-owner-request"},"owner-request-validation-not-redacted")
        publish("legacy-and-auth",native_loopback_listener=True,mandatory_bearer=True,legacy_registry_create_cancel=True,
                relative_unc_refused=True,invalid_body_redacted=True)
        manifest=out/"外部 Agent 清单.json"
        p=subprocess.run([str(runtime),"-I","-B","-X","utf8",str(runner),"example-manifest","--output",str(manifest)],
            env=env,cwd=out,capture_output=True,timeout=45)
        need(p.returncode==0 and manifest.is_file(),"actual-sample-manifest-failed")
        run_id,activation,root=prepare("actual-owner-rest-short",123456789)
        request("POST",BASE,{"request_id":"actual-owner-rest-short","seed":123456789,"manifest_path":str(manifest)},expect=409)
        request("POST",BASE+"/"+run_id+"/start",{**activation,"activation_sha256":"0"*64},expect=409)
        need(not (root/"private-attempt.json").exists(),"forged-activation-created-attempt")
        request("GET",BASE+"/"+run_id+"/result",expect=409)
        request("GET","/control/runs/"+run_id,expect=404)
        publish("prepared",owner_prepare_no_market=True,duplicate_prepare_refused=True,forged_activation_refused=True,
                original_registry_separate=True,precommit_sha256=activation["precommit_sha256"],activation_sha256=activation["activation_sha256"])
        t=time.perf_counter()
        request("POST",BASE+"/"+run_id+"/start",activation,expect=202)
        request("POST",BASE+"/"+run_id+"/start",activation,expect=409)
        request("POST",BASE+"/"+run_id+"/stop",{**activation,"precommit_sha256":"0"*64},expect=409)
        v=poll(run_id,lambda x:x["state"]=="running" and x.get("progress") and
            x["progress"]["reported_completed_windows"]>=24 and x["progress"]["reported_completed_decisions"]>=6)
        progress=v["progress"];n=progress["reported_completed_decisions"]
        need(progress["reported_phase"]=="actual-formal-windows" and not v["ranking_eligible"]
             and not v["actual_terminal_ack_verified"] and not v["result_available"],"short-rest-progress-scope-differs")
        decisions=rows(root/"operator/private-actual-decision-applications.jsonl",n)
        actions=sum(len(d["decision"]["actions"]) for d in decisions)
        accepted=sum(bool(r["accepted"]) for d in decisions for r in d["receipts"])
        fills=sum(len(r["trades"]) for d in decisions for r in d["receipts"])
        fee_rows=rows(root/"operator/private-actual-own-fee-pages.jsonl",n)
        receipts=[r for row in fee_rows for page in row["pages"] for r in page["receipts"]]
        paid=sum(r["paid_fee_minor"] for r in receipts);positive=sum(r["paid_fee_minor"]>0 for r in receipts)
        need(actions>0 and accepted>0 and fills>0 and paid>0 and positive>0,"no-genuine-paid-short-actions")
        publish("actual-paid-progress",actual_windows=progress["reported_completed_windows"],actual_decisions=n,
            actual_actions=actions,actual_accepted=accepted,actual_fills=fills,actual_positive_paid_receipts=positive,
            actual_paid_fee_minor=paid,progress_scope_bounded=True,duplicate_start_refused=True,forged_stop_refused=True,
            short_start_seconds=time.perf_counter()-t)
        request("POST",BASE+"/"+run_id+"/stop",activation,expect=202)
        v=poll(run_id,lambda x:x["state"]=="stopped-retained",timeout=120)
        stopped=json.loads((root/"safe-local-product-status.json").read_bytes())
        need(v["stop_requested"] and v["credential_cleanup_verified"] and not v["result_available"]
            and not v["actual_terminal_ack_verified"] and not v["independent_actual_settlement_verified"]
            and stopped["actual_host_process"]["failure"]=="owner-stop-requested"
            and not (root/"private-session.json").exists() and not (root/"private-session.json.tmp").exists()
            and not (root/"safe-independent-local-result.json").exists(),"protected-rest-stop-or-cleanup-differs")
        repeat=request("POST",BASE+"/"+run_id+"/stop",activation,expect=202)[1]
        need(repeat["state"]=="stopped-retained" and repeat["credential_cleanup_verified"],"duplicate-stop-not-idempotent")
        request("GET",BASE+"/"+run_id+"/result",expect=409)
        artifacts=request("GET",BASE+"/"+run_id+"/artifacts",expect=200)[1]
        need(artifacts["verified_result"] is None,"partial-result-link-exposed")
        request("GET",BASE+"/"+run_id+"/artifacts/private-session.json",expect=404)
        publish("actual-rest-stop",actual_protected_stop=True,credential_cleanup=True,duplicate_stop_idempotent=True,
            no_completed_result=True,no_terminal_ack=True,native_host_process=stopped["actual_host_process"],
            elapsed_seconds=time.perf_counter()-t)
        # Separate synthetic pre-spawn crash fixture; NO additional actual market.
        orphan,orphan_key,orphan_root=prepare("synthetic-pre-spawn-orphan",987654321)
        stop_server()
        rec=local/"MarketWorld-owner-control-index-v1"/(orphan+".json")
        value=json.loads(rec.read_bytes())
        need(value["phase"]=="prepared" and not (orphan_root/"private-attempt.json").exists(),"synthetic-orphan-not-pristine")
        value["phase"]="start-issued"
        temp=rec.with_suffix(".synthetic.tmp");temp.write_bytes(canonical(value));os.replace(temp,rec)
        launch_server()
        retained=request("GET",BASE+"/"+run_id,expect=200)[1]
        need(retained["state"]=="stopped-retained" and retained["credential_cleanup_verified"],"stopped-state-not-retained-after-restart")
        observed=request("GET",BASE+"/"+orphan,expect=200)[1]
        need(observed["state"]=="interrupted-unverified" and not observed["result_available"],"orphan-not-reconciled-conservatively")
        request("POST",BASE+"/"+orphan+"/start",orphan_key,expect=409)
        request("POST",BASE,{"request_id":"overlap-orphan","seed":1,"manifest_path":str(manifest)},expect=409)
        need(not (orphan_root/"private-attempt.json").exists() and not (orphan_root/"operator").exists(),"orphan-automatically-restarted")
        publish("restart-verified",status="verified-short-native-rest-not-full",actual_stop_retained_after_restart=True,
            synthetic_pre_spawn_orphan_no_market=True,orphan_resume_refused=True,overlap_unverified_attempt_refused=True)
    except BaseException as exc:
        state["status"]="failed"
        state["failure_class"]=type(exc).__name__
        if isinstance(exc,Reject):state["controlled_reason"]=str(exc)
        raise
    finally:
        if proc is not None and proc.poll() is None and run_id is not None and activation is not None:
            try:request("POST",BASE+"/"+run_id+"/stop",activation,timeout=60)
            except Exception:pass
        try:stop_server()
        finally:proof.write_bytes(canonical(state))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path);p.add_argument("output",type=Path);p.add_argument("addon",type=Path)
    a=p.parse_args();run(a.archive.absolute(),a.output.absolute(),a.addon.absolute())
