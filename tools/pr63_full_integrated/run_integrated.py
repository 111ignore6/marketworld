"""One precommitted actual integrated Windows 720/180 research session; no rerolls."""
from __future__ import annotations

import hashlib
import json
import os
import platform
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
                "--private-fill-paging-v1","--terminal-receipt-v2","--expected-plan-sha",pre["plan_commitment"]]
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
            cc=child.wait(timeout=1200);require(cc==0,f"independent client exited {cc}")
            hc=host.wait(timeout=180);require(hc==0,f"operator host exited {hc}")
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
    checkpoint["error"]=str(exc).replace(token if 'token' in locals() and token else "NO_TOKEN_PLACEHOLDER","<redacted>").replace(url if 'url' in locals() and url else "NO_URL_PLACEHOLDER","<redacted>")[:350]
    trace=root/"client.jsonl"
    if trace.exists():
        checkpoint["trace_sha256"]=sha(trace)
        last_round=0;rows=0;last_kind=None
        for line in trace.read_text(encoding="utf8",errors="replace").splitlines():
            try:
                r=json.loads(line);rows+=1;last_kind=r.get("kind")
                if last_kind=="decision":last_round=r.get("window",{}).get("round",last_round)
            except ValueError:pass
        checkpoint.update(trace_rows=rows,last_kind=last_kind,last_round=last_round)
    for name in ("host.stderr","client.stderr"):
        p=root/name
        if p.exists():
            lines=p.read_text(encoding="utf8",errors="replace").splitlines()
            # Last exception text only, no raw packet/log, redact credentials.
            if lines:
                checkpoint[name+"_tail"]=lines[-1].replace(token if 'token' in locals() and token else "NO_TOKEN_PLACEHOLDER","<redacted>").replace(url if 'url' in locals() and url else "NO_URL_PLACEHOLDER","<redacted>")[:250]
    write(safe,checkpoint);print(json.dumps(checkpoint,sort_keys=True),flush=True);raise
