"""One precommitted actual integrated Windows 720/180 research session; no rerolls."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import marketworld
from marketworld.scenarios.paced_http_full_runtime import source_attestation
from marketworld.scenarios.paced_http_full_plan import Plan, ROLE_SIZING, MOMENTUM_ANCHOR
from marketworld.scenarios.product_research import digest

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v): p.write_text(json.dumps(v,sort_keys=True,indent=2)+"\n",encoding="utf8")
def require(ok, msg):
    if not ok:raise RuntimeError(msg)

root=Path(sys.argv[1]).resolve();root.mkdir()
prepath=Path(sys.argv[2]).resolve();solver=Path(sys.argv[3]).resolve()
pre=json.loads(prepath.read_bytes())
(root/"precommit.json").write_bytes(prepath.read_bytes())
safe=root/"safe-status.json"
checkpoint={"stage":"preflight","success":False,"precommit_sha256":sha(prepath)}
write(safe,checkpoint)
try:
    require(sha(prepath)==sys.argv[4],"external precommit SHA differs")
    require(platform.system()=="Windows" and platform.machine().lower() in ("amd64","x86_64"),"native Windows x64 required")
    require(sha(solver)==pre["solver_sha256"],"entrant bytes differ")
    package=Path(marketworld.__file__).parent/"scenarios"
    require(all(sha(package/name)==expected for name,expected in pre["exact_source_sha256"].items()),"exact installed source hash mismatch")
    require(source_attestation()["commitment"]==pre["source_attestation"],"actual host attestation")
    fixture=package/"fixtures/exam_stimulus_known_demo.json"
    p=Plan("v2-scripted",fixture,role_sizing=ROLE_SIZING,momentum_anchor=MOMENTUM_ANCHOR)
    require(p.commitment==pre["plan_commitment"],"plan commitment")
    require(pre["invocation"]["argv"]==["{PYTHON_EXECUTABLE}","-I","-B","{SOLVER_ARTIFACT}"],"frozen solver invocation")
    checkpoint["stage"]="actual-starting";write(safe,checkpoint)
    host=None;child=None;token="";url=""
    with (root/"host.stderr").open("w",encoding="utf8") as herr, (root/"client.stderr").open("w",encoding="utf8") as cerr, (root/"client.jsonl").open("w",encoding="utf8") as trace:
        try:
            args=[sys.executable,"-B","-X","utf8","-m","marketworld.scenarios.paced_http_full_runtime",str(root/"market"),
                "--profile","v2-scripted","--role-sizing","role-notional-sizing-v1",
                "--momentum-anchor","prior-traded-close-v1","--aggregate-top-depth",
                "--private-fill-paging-v1","--terminal-receipt-v2","--terminal-failure-retention-v1","--expected-plan-sha",pre["plan_commitment"]]
            host=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=herr,text=True,encoding="utf8")
            line=host.stdout.readline()
            if not line:
                herr.flush()
                last=(root/"host.stderr").read_text(encoding="utf8",errors="replace").splitlines()[-1:]
                raise RuntimeError("host no credential line: "+(last[0][:300] if last else "no detail"))
            startup=json.loads(line);token=startup["entrant_token"];url=startup["url"]
            require(startup["plan_commitment"]==pre["plan_commitment"] and startup["transport_commitment"]==pre["transport_commitment"],"actual startup edition differs")
            # Actual service contract preflight, before readiness or participant process.
            with urllib.request.urlopen(url+"/contract",timeout=10) as response:
                actual_contract=json.loads(response.read())
            require(actual_contract["version"]=="marketworld-http-paced-accelerated-product-research-v1"
                    and actual_contract["plan_commitment"]==pre["plan_commitment"]
                    and actual_contract["transport_commitment"]==pre["transport_commitment"]
                    and digest(actual_contract["transport_identity"])==pre["transport_commitment"]
                    and actual_contract["terminal_receipt_protocol"]=="terminal-receipt-v2"
                    and actual_contract["private_fill_paging_protocol"]=="same-window-private-fill-v1"
                    and actual_contract["role_sizing"]["version"]=="role-notional-sizing-v1"
                    and actual_contract["momentum_anchor"]["version"]=="prior-traded-close-v1"
                    and actual_contract["market_depth"]["version"]=="aggregate-top-depth-v1"
                    and not actual_contract["ranking_eligible"] and not actual_contract["score_eligible"],
                    "actual advertised endpoint differs from frozen edition")
            checkpoint["stage"]="entrant-started";write(safe,checkpoint)
            env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP") if k in os.environ}
            env.update(MW_PRODUCT_URL=url,MW_PRODUCT_ENTRANT_TOKEN=token)
            child=subprocess.Popen([sys.executable,"-I","-B",str(solver)],cwd=solver.parent,env=env,stdout=trace,stderr=cerr)
            cc=child.wait(timeout=1200)
            # Let the already accepted market progression and its bounded terminal
            # gate finish. Never supply a missing decision or ACK on the entrant's behalf.
            checkpoint["client_exit_code"]=cc;write(safe,checkpoint)
            hc=host.wait(timeout=180)
            checkpoint["host_exit_code"]=hc;write(safe,checkpoint)
            require(cc==0,f"independent client exited {cc}")
            require(hc==0,f"operator host exited {hc}")
        finally:
            for proc in (child,host):
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    m=root/"market";result=json.loads((m/"public-result.json").read_bytes())
    require(result["complete_logical_session"] and result["terminal_ack"] and result["independent_market_replay"],"operator completion absent")
    require(result["plan_commitment"]==pre["plan_commitment"] and result["transport_commitment"]==pre["transport_commitment"],"result edition differs")
    receipt={"precommit_sha256":sha(prepath),"solver_sha256":sha(solver),
             "trace_sha256":sha(root/"client.jsonl"),"result_sha256":sha(m/"public-result.json"),
             "evidence_sha256":sha(m/"full-evidence.json"),"plan_commitment":pre["plan_commitment"],
             "transport_commitment":pre["transport_commitment"],"platform":platform.platform()}
    write(root/"operator-receipt.json",receipt)
    checkpoint.update(stage="actual-host-client-complete",success=True,operator_receipt_sha256=sha(root/"operator-receipt.json"),trace_sha256=receipt["trace_sha256"])
    write(safe,checkpoint);print(json.dumps(checkpoint,sort_keys=True),flush=True)
except Exception as exc:
    checkpoint["error_type"]=type(exc).__name__
    message=str(exc)
    if re.fullmatch(r"(?:independent client|operator host) exited -?\d+",message):
        checkpoint["error"]=message
    else:
        checkpoint["error_sha256"]=hashlib.sha256(message.encode()).hexdigest()
    trace=root/"client.jsonl"
    if trace.exists():
        checkpoint["trace_sha256"]=sha(trace)
        last_round=0;rows=0;last_kind=None;accepted_rounds=[];terminal_seen=False;ack_seen=False
        for line in trace.read_text(encoding="utf8",errors="replace").splitlines():
            try:
                r=json.loads(line);rows+=1;last_kind=r.get("kind")
                if last_kind=="decision":
                    last_round=r.get("window",{}).get("round",last_round)
                    if r.get("status")==202:accepted_rounds.append(last_round)
                if last_kind=="terminal":terminal_seen=True
                if last_kind=="ack" and r.get("status")==200:ack_seen=True
            except ValueError:pass
        checkpoint.update(trace_rows=rows,last_kind=last_kind,last_round=last_round,accepted_round_count=len(set(accepted_rounds)),terminal_seen=terminal_seen,ack_seen=ack_seen)
    retained=root/"market"/"private-terminal-failure-evidence.json"
    if retained.exists():
        checkpoint["private_terminal_failure_sha256"]=sha(retained)
        try:
            private=json.loads(retained.read_bytes())
            valid=(private["terminal_ack"] is False and private["ranking_eligible"] is False and private["score_eligible"] is False and private["retention_protocol"]=="terminal-failure-private-v1")
            checkpoint["retained_failure_schema_valid"]=valid
            if valid:checkpoint.update(market_recovery_verified=private["recovery_verified"],market_windows=private["market_windows"],decision_windows=private["decision_windows"])
        except (ValueError,KeyError,TypeError):checkpoint["retained_failure_schema_valid"]=False
    db=root/"market"/"full.sqlite3"
    if db.exists():
        checkpoint["private_db_sha256"]=sha(db)
        if checkpoint.get("retained_failure_schema_valid"):checkpoint["private_db_matches_retained_replay"]=checkpoint["private_db_sha256"]==private.get("db_sha256")
    for name in ("host.stderr","client.stderr"):
        p=root/name
        if p.exists():
            lines=p.read_text(encoding="utf8",errors="replace").splitlines()
            checkpoint[name+"_sha256"]=sha(p)
            # Never publish arbitrary exception text: it may quote a private packet.
            if lines:
                exception_name=re.match(r"([A-Za-z_][A-Za-z0-9_.]*):",lines[-1])
                winerror=re.search(r"\[WinError (\d+)\]",lines[-1])
                if exception_name:checkpoint[name+"_type"]=exception_name.group(1)
                if winerror:checkpoint[name+"_winerror"]=int(winerror.group(1))
    write(safe,checkpoint);print(json.dumps(checkpoint,sort_keys=True),flush=True);raise SystemExit(1) from None
